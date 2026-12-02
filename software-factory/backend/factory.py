"""The orchestrator: runs the agents one after another, like an assembly line."""
import asyncio
import os
import re
import shutil

from agent import WORKSPACE, generate, read_file, reset_workspace, run_tests
from agents import AGENTS

UI_TEMPLATE = os.path.join(os.path.dirname(__file__), "ui_template.py")
STAGE_SECONDS = 60   # every stage gets at most one minute
MAX_FIX_ROUNDS = 3   # how many times the debugger may try to fix failing tests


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
    """The given files as text. The space is shared equally between the files."""
    if not names:
        return ""
    return "".join(f"\n\n===== {n} =====\n{cut(read_file(n), limit // len(names))}" for n in names)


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
async def work(name, task, send):
    """Run one agent as one stage. A stage may take at most STAGE_SECONDS."""
    await send({"type": "stage", "name": name, "status": "running"})
    agent = AGENTS[name]
    try:
        await asyncio.wait_for(generate(name, agent["prompt"], task, send, agent["max_tokens"],
                                        root_only=agent.get("root_only", False)), STAGE_SECONDS)
    except asyncio.TimeoutError:
        raise RuntimeError(f"The {name} agent needed more than {STAGE_SECONDS} seconds (usually Groq's "
                           "rate limit). Wait a minute and press Build project again.")
    await send({"type": "stage", "name": name, "status": "done"})
    await send({"type": "files"})


async def check_tests(send, attempt):
    """The factory itself runs the tests (no model needed) and reports the result."""
    passed, output = await asyncio.to_thread(run_tests)
    await send({"type": "tests", "passed": passed, "attempt": attempt, "output": output})
    return passed, output


async def debug_loop(send, output, progress):
    """Let the debugger fix the code until the tests pass (max MAX_FIX_ROUNDS rounds)."""
    agent = AGENTS["debugging"]
    for attempt in range(1, MAX_FIX_ROUNDS + 1):
        progress["round"] = attempt
        names = debug_files(output)
        task = (f"The tests failed (fix round {attempt}).\n\nTEST OUTPUT:\n{cut(output, 1500)}"
                + doc("docs/requirements.md", 1200) + files_text(names, 3000 * len(names)))
        try:
            await generate("debugging", agent["prompt"], task, send, agent["max_tokens"], say_intro=True, root_only=True)
        except RuntimeError as e:  # a bad answer from the debugger must not stop the build: try the next round
            await send({"type": "note", "text": str(e)})
        await send({"type": "files"})
        passed, output = await check_tests(send, attempt)
        if passed:
            return True
    return False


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

    # 5: run the tests. While they fail, the debugger gets one minute in total to fix them.
    passed, output = await check_tests(send, 0)
    if passed:
        await send({"type": "stage", "name": "debugging", "status": "skipped"})
    else:
        await send({"type": "stage", "name": "debugging", "status": "running"})
        progress = {"round": 0}
        try:
            passed = await asyncio.wait_for(debug_loop(send, output, progress), STAGE_SECONDS)
        except asyncio.TimeoutError:
            await send({"type": "note", "text": f"Debugging stopped after {STAGE_SECONDS} seconds."})
            passed, _ = await check_tests(send, progress["round"] + 1)
        await send({"type": "stage", "name": "debugging", "status": "done" if passed else "failed"})

    # 6: documentation
    status = "all tests pass" if passed else "some tests still fail after the debugger's attempts"
    await work("docs", f"Write README.md. Test status: {status}." + code_text(4000, skip=("ui.py",)), send)

    await send({"type": "done", "passed": passed, "run": how_to_run()})
