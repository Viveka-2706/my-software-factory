"""The orchestrator: runs the agents one after another, like an assembly line."""
import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from agent import WORKSPACE, generate, rate_wait, read_file, reset_workspace, run_tests
from agents import AGENTS

UI_TEMPLATE = os.path.join(os.path.dirname(__file__), "ui_template.py")
STAGE_SECONDS = 60   # every stage gets at most one minute (the debugger: one minute per fix round)
SMOKE_SECONDS = 10  # how long main.py may run in the smoke run
MAX_FIX_ROUNDS = 4   # how many times the debugger may try to fix the problems


# ---------- small helpers that keep every task short (Groq's free tier: 8000 tokens per minute) ----------
def cut(text, limit):
    return text if len(text) <= limit else text[:limit] + "\n...(cut, too long)"


def doc(path, limit):
    """One of the docs as text, so the agent gets it in its task."""
    try:
        return f"\n\n===== {path} =====\n{cut(read_file(path), limit)}"
    except OSError:
        return ""


def py_files(include_tests=True, skip=()):
    return [n for n in sorted(os.listdir(WORKSPACE))
            if n.endswith(".py") and n not in skip and (include_tests or not n.startswith("test_"))]


def files_text(names, limit):
    """The given files as text. Small files are shown in full, and the space they do not need
    goes to the bigger files, so as little as possible is cut."""
    contents = {n: read_file(n) for n in names}
    shown, left = {}, limit
    for i, n in enumerate(sorted(names, key=lambda n: len(contents[n]))):
        share = left // (len(names) - i)
        shown[n] = cut(contents[n], share)
        left -= min(len(contents[n]), share)
    return "".join(f"\n\n===== {n} =====\n{shown[n]}" for n in names)


def code_text(limit, skip=()):
    """The source files (without tests) as text."""
    return files_text(py_files(include_tests=False, skip=skip), limit)


def debug_files(output):
    """The files the debugger gets, IN FULL (it has to write changed files out again, so a cut-off file would
    be a problem): first the files named in the pytest output, then the tests, then the source modules.
    main.py is only included if the pytest output names it. At most 3 files, to stay within Groq's limit."""
    existing = py_files()
    named = []
    for name in re.findall(r"[\w.\\/-]+\.py", output):
        name = os.path.basename(name.replace("\\", "/"))
        if name in existing and name not in named and name != "ui.py":
            named.append(name)
    tests = [n for n in existing if n.startswith("test_")]
    sources = [n for n in existing if not n.startswith("test_") and n not in ("main.py", "ui.py")]
    names = []
    for n in named + tests + sources:
        if n not in names:
            names.append(n)
    return names[:3]


def failure_summary(output):
    """All problems on a few lines first (pytest's own summary), then the start of the output."""
    lines = [l for l in output.splitlines() if l.startswith(("FAILED", "ERROR"))]
    if not lines:
        return cut(output, 1500)
    details = output.split("short test summary info")[0]  # the summary is already shown above
    return "ALL PROBLEMS:\n" + cut("\n".join(lines), 800) + "\n\nDETAILS:\n" + cut(details, 1200)


def count_tests(text):
    return len(re.findall(r"^\s*def test_", text, re.M))


def tests_not_removed(files):
    """Reject a debugger answer that deletes tests instead of fixing them."""
    for path, content in files.items():
        if os.path.basename(path).startswith("test_") and os.path.exists(os.path.join(WORKSPACE, path)):
            before, after = count_tests(read_file(path)), count_tests(content)
            if after < before:
                return (f"{path} had {before} tests but your version has only {after}. "
                        "Never delete tests: fix them instead.")
    return ""


def how_to_run():
    """Run instructions built from the files that exist (no model call needed)."""
    names = os.listdir(WORKSPACE)
    steps = [{"text": "Download the project with the button above and unzip it."},
             {"text": "Open a terminal inside the unzipped folder (use python3 instead of python on Mac or Linux)."}]
    if "main.py" in names:
        steps.append({"text": "Start the program:", "command": "python main.py"})
    else:
        steps.append({"text": "There is no main.py. Read README.md to see how to use the code."})
    if any(n.startswith("test_") for n in names):
        steps.append({"text": "Run the tests (needs pytest, install it with: pip install pytest):",
                      "command": "python -m pytest"})
    if "README.md" in names:
        steps.append({"text": "Usage examples are in README.md (click it in the Project files list)."})
    return steps


# ---------- the stages ----------
async def within_limit(coro, seconds):
    """Like asyncio.wait_for, but the time spent waiting for Groq's rate limit does not count:
    that wait is not the agent's fault. Raises asyncio.TimeoutError if the agent itself is too slow."""
    task = asyncio.ensure_future(coro)
    started, waited_before = time.monotonic(), rate_wait["seconds"]
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=0.5)
            if done:
                return task.result()
            working = time.monotonic() - started - (rate_wait["seconds"] - waited_before)
            if working > seconds:
                task.cancel()
                raise asyncio.TimeoutError()
    except asyncio.CancelledError:  # the build was stopped
        task.cancel()
        raise


async def work(name, task, send):
    """Run one agent as one stage. A stage may take at most STAGE_SECONDS."""
    await send({"type": "stage", "name": name, "status": "running"})
    agent = AGENTS[name]
    try:
        await within_limit(generate(name, agent["prompt"], task, send, agent["max_tokens"],
                                    root_only=agent.get("root_only", False)), STAGE_SECONDS)
    except asyncio.TimeoutError:
        raise RuntimeError(f"The {name} agent needed more than {STAGE_SECONDS} seconds of work (time spent "
                           "waiting for Groq's rate limit is not counted). Press Build project again.")
    await send({"type": "stage", "name": name, "status": "done"})
    await send({"type": "files"})


# Typed answers for the smoke run. Each prompt of the program takes the next line, so the list mixes text and numbers.
SMOKE_ANSWERS = ["Hello123!", "Sample", "5", "10", "2000-01-01", "sample@example.com", "1"]


def smoke_run():
    """Start main.py a few times with typed answers, like a user would, and look for a crash (a traceback).
    The tests do not cover main.py, so this finds mistakes such as calling a method that does not exist.
    It runs in a temporary copy, so no data files appear in the project. Returns "" if all is well."""
    if not os.path.exists(os.path.join(WORKSPACE, "main.py")):
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        for name in py_files(include_tests=False):
            shutil.copy(os.path.join(WORKSPACE, name), tmp)
        for choice in ("1", "2", "3"):  # try the first three menu options
            typed = "\n".join([choice] + SMOKE_ANSWERS * 4) + "\n"
            try:
                r = subprocess.run([sys.executable, "main.py"], cwd=tmp, input=typed, capture_output=True,
                                   text=True, errors="replace", timeout=SMOKE_SECONDS,
                                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            except subprocess.TimeoutExpired:
                continue  # waiting for the keyboard (for example a password prompt) is not a crash
            error = r.stderr.strip()
            last_line = error.splitlines()[-1] if error else ""
            # running out of typed answers (EOFError) is normal, any other traceback is a bug
            if "Traceback" in error and not last_line.startswith("EOFError"):
                return f"main.py crashed when menu option {choice} was used with typed answers:\n{error[-1200:]}"
    return ""


async def check_tests(send, attempt):
    """The factory itself checks the project (no model needed): the tests, then a smoke run of main.py."""
    passed, output = await asyncio.to_thread(run_tests)
    if passed:
        problem = await asyncio.to_thread(smoke_run)
        if problem:
            passed = False
            output += f"\n\nMAIN.PY CHECK:\n{problem}\n1 problem found when running main.py"
    await send({"type": "tests", "passed": passed, "attempt": attempt, "output": output})
    return passed, output


async def fix_round(send, output, attempt, history):
    """One round: the debugger gets the problems and the files, then the factory checks the project again."""
    agent = AGENTS["debugging"]
    names = debug_files(output)
    earlier = ("\n\nEARLIER FIX ATTEMPTS (the problem is NOT solved yet, so try something different):\n"
               + "\n".join(history)) if history else ""
    task = (f"The checks failed (fix round {attempt}). Find the problems and fix them.\n\n"
            f"CHECK OUTPUT:\n{failure_summary(output)}" + earlier
            + doc("docs/requirements.md", 1200) + files_text(names, 9000))
    try:
        intro = await generate("debugging", agent["prompt"], task, send, agent["max_tokens"], say_intro=True,
                               root_only=True, check=tests_not_removed, effort=agent["effort"])
        if intro:
            history.append(f"Round {attempt}: {cut(intro, 200)}")
    except RuntimeError as e:  # a bad answer from the debugger must not stop the build: try the next round
        await send({"type": "note", "text": str(e)})
    await send({"type": "files"})
    return await check_tests(send, attempt)


async def debug_loop(send, output):
    """Let the debugger fix the problems (max MAX_FIX_ROUNDS rounds, each round gets STAGE_SECONDS)."""
    history = []  # what the debugger said it did in earlier rounds, so it does not repeat itself
    for attempt in range(1, MAX_FIX_ROUNDS + 1):
        try:
            passed, output = await within_limit(fix_round(send, output, attempt, history), STAGE_SECONDS)
        except asyncio.TimeoutError:
            await send({"type": "note", "text": f"Fix round {attempt} stopped after {STAGE_SECONDS} seconds."})
            passed, output = await check_tests(send, attempt)  # the files may have changed: check again
        if passed:
            return True, output
    return False, output  # the output tells what is still wrong


async def run_factory(request, send):
    reset_workspace()
    shutil.copy(UI_TEMPLATE, os.path.join(WORKSPACE, "ui.py"))  # the same neat screen layout for every project
    await send({"type": "start", "text": request})
    await send({"type": "note", "text": "Added ui.py: the shared helper that gives every program a neat screen layout."})
    await send({"type": "files"})

    # 1-4: requirements -> design -> coding -> testing. Each agent gets only what it needs.
    await work("requirements", f"User request:\n{request}\n\nWrite docs/requirements.md.", send)
    await work("design", "Write docs/design.md." + doc("docs/requirements.md", 1500), send)
    await work("coding", "Write the code for this project."
               + doc("docs/requirements.md", 1500) + doc("docs/design.md", 2500), send)
    await work("testing", "Write the tests." + doc("docs/requirements.md", 1500)
               + code_text(5000, skip=("main.py", "ui.py")), send)

    # 5: check the project (tests + a run of main.py). While it fails, the debugger fixes it (max 3 rounds).
    passed, output = await check_tests(send, 0)
    if passed:
        await send({"type": "stage", "name": "debugging", "status": "skipped"})
    else:
        await send({"type": "stage", "name": "debugging", "status": "running"})
        passed, output = await debug_loop(send, output)
        await send({"type": "stage", "name": "debugging", "status": "done" if passed else "failed"})

    # 6: documentation
    status = "all checks pass" if passed else "some checks still fail after the debugger's attempts"
    await work("docs", f"Write README.md. Test status: {status}." + code_text(4000, skip=("ui.py",)), send)

    problems = "" if passed else failure_summary(output)[:700]  # shown under the banner when something is still wrong
    await send({"type": "done", "passed": passed, "run": how_to_run(), "problems": problems})


async def run_fix(send):
    """Another try at fixing the project that is already in the workspace (after a build that ended with
    problems). No new requirements, design or code: only the checks and the debugger rounds."""
    await send({"type": "fix_start"})
    passed, output = await check_tests(send, 0)
    await send({"type": "stage", "name": "debugging", "status": "running"})
    if not passed:
        passed, output = await debug_loop(send, output)
    await send({"type": "stage", "name": "debugging", "status": "done" if passed else "failed"})
    if passed:  # the README says whether the checks pass, so write it again
        await work("docs", "Write README.md. Test status: all checks pass." + code_text(4000, skip=("ui.py",)), send)
    problems = "" if passed else failure_summary(output)[:700]
    await send({"type": "done", "passed": passed, "run": how_to_run(), "problems": problems})
