"""The building block of the factory: file helpers, the model call and the file writer for the agents."""
import asyncio
import os
import shutil
import subprocess
import sys

from dotenv import load_dotenv
from groq import APIStatusError, AsyncGroq, RateLimitError

load_dotenv()
client = AsyncGroq()  # reads GROQ_API_KEY from backend/.env
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# All agents can only touch files inside this folder
WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "workspace"))
os.makedirs(WORKSPACE, exist_ok=True)


# ---------- files ----------
def safe_path(p):
    full = os.path.abspath(os.path.join(WORKSPACE, p))
    if os.path.commonpath([WORKSPACE, full]) != WORKSPACE:
        raise ValueError("Path is outside the workspace")
    return full


def reset_workspace():
    """Empty the workspace before a new project is built."""
    for name in os.listdir(WORKSPACE):
        if name == ".gitkeep":
            continue
        path = os.path.join(WORKSPACE, name)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)


def read_file(path):
    with open(safe_path(path), "r", encoding="utf-8") as f:
        return f.read() or "(this file is empty)"


def write_file(path, content):
    full = safe_path(path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Wrote {len(content)} characters to {path}"


def run_tests():
    """Run pytest in the workspace. Returns (passed, output). The factory calls this itself."""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"],
            cwd=WORKSPACE, capture_output=True, text=True, errors="replace", timeout=30,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})  # no stale .pyc files
        return r.returncode == 0, (r.stdout + r.stderr).strip()[-3000:]
    except subprocess.TimeoutExpired:
        return False, "Error: tests timed out after 30 seconds"


# ---------- talking to the model ----------
rate_wait = {"seconds": 0.0}  # total time spent waiting for Groq's rate limit (the factory does not count it)


async def call_model(messages, send, max_tokens, effort="low"):
    """One model call. max_tokens limits the length of the answer: shorter answers are faster
    and use less of Groq's tokens-per-minute limit."""
    for attempt in range(5):
        try:
            extra = {"max_completion_tokens": max_tokens}
            if "gpt-oss" in MODEL:  # a reasoning model: "low" is fast, "medium" thinks longer (for hard problems)
                extra["reasoning_effort"] = effort
            return await client.chat.completions.create(
                model=MODEL, messages=messages, temperature=0.2, extra_body=extra)
        except RateLimitError as e:
            wait = 15 * (attempt + 1)
            try:  # Groq tells us how long to wait
                wait = max(3, int(float(e.response.headers["retry-after"])) + 1)
            except (KeyError, ValueError, AttributeError):
                pass
            rate_wait["seconds"] += wait
            await send({"type": "note", "text": f"Groq rate limit reached. Waiting {wait} seconds..."})
            await asyncio.sleep(wait)
        except APIStatusError as e:
            if e.status_code == 413:
                raise RuntimeError("The request is bigger than your Groq token limit per minute. "
                                   "Try a smaller project idea, or use a model or plan with a higher limit.")
            raise
    raise RuntimeError("Groq kept refusing the request. Wait a minute and try again.")


# files the factory provides: the agents may not overwrite them
PROTECTED = ("ui.py",)


# ---------- every agent answers with files ----------
def strip_fence(body):
    """Remove a ``` fence the model may have put around the file content."""
    lines = body.strip("\n").split("\n")
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
        lines = lines[1:-1]
    return "\n".join(lines) + "\n"


def parse_files(text):
    """Find '=== FILE: path ===' ... '=== END FILE ===' blocks in the model's answer."""
    files = {}
    for chunk in text.split("=== FILE:")[1:]:
        header, _, body = chunk.partition("\n")
        path = header.replace("===", "").strip()
        body = body.split("=== END FILE ===")[0]
        if path and body.strip():
            files[path] = strip_fence(body)
    return files


def is_nested(path):
    """True if the path is inside a folder (for example logic/data.py)."""
    return "/" in os.path.normpath(path).replace("\\", "/")


def syntax_problem(files):
    """A message about the first Python file that cannot be compiled (or "" if all are fine)."""
    for path, content in files.items():
        if path.endswith(".py") and os.path.normpath(path) not in PROTECTED:
            try:
                compile(content, path, "exec")
            except SyntaxError as e:
                return f"{path} has a syntax error on line {e.lineno}: {e.msg}."
    return ""


async def generate(name, system, task, send, max_tokens, say_intro=False, root_only=False, check=None, effort="low"):
    """One agent = one model call. The answer contains the files and the factory saves them.
    There are no tool calls, so there is no JSON that can break.
    root_only=True: every file must sit directly in the project root (no folders or packages).
    Every Python file in the answer is checked for syntax errors. check(files) may return another reason to
    reject the answer. A rejected answer is asked for again once. Returns the text before the first file."""
    await send({"type": "note", "text": f"{name.capitalize()} agent is working..."})
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    files, text, problem = {}, "", ""
    for _ in range(2):
        response = await call_model(messages, send, max_tokens, effort)
        used = getattr(getattr(response, "usage", None), "total_tokens", None)
        if used:  # shown in the activity log, so a slow build can be explained (Groq allows 8000 per minute)
            await send({"type": "note", "text": f"{name.capitalize()} agent used {used} tokens."})
        text = response.choices[0].message.content or ""
        files = parse_files(text)
        too_long = response.choices[0].finish_reason == "length"  # the answer hit the token limit
        nested = [p for p in files if root_only and is_nested(p)]
        problem = (syntax_problem(files) or (check(files) if check else "")) if files else ""
        if files and not too_long and not nested and not problem:
            break
        if too_long:
            hint = ("Your answer was cut off because it was too long. Answer again, much shorter: fewer lines, "
                    "fewer comments, no extra features.")
        elif problem:
            hint = f"{problem} Answer again with ALL files, with this problem fixed."
        elif nested:
            hint = (f"These files are inside folders: {', '.join(nested)}. Not allowed: every file must be directly "
                    "in the project root, with no folders and no packages. Answer again with all files in the root.")
        else:
            hint = ("I could not find any file in your answer. Answer again using exactly this format for every "
                    "file:\n=== FILE: path ===\n(content)\n=== END FILE ===")
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": hint}]
    if not files:
        raise RuntimeError(f"The {name} agent did not return any files. Press Build project to try again.")
    if problem:  # still wrong after the second try: saving it would make the project worse
        raise RuntimeError(f"The {name} agent's answer was rejected: {problem} Press Build project to try again.")
    nested = [p for p in files if root_only and is_nested(p)]
    if nested:  # still inside folders after the second try: saving only some files would break the project
        raise RuntimeError(f"The {name} agent kept putting files in folders ({', '.join(nested)}). "
                           "Press Build project to try again.")

    intro = text.split("=== FILE:")[0].strip()
    if say_intro and intro:
        await send({"type": "say", "agent": name, "text": intro[:300]})
    for path, content in files.items():
        await send({"type": "tool", "agent": name, "name": "write_file", "info": path})
        if os.path.normpath(path) in PROTECTED:
            out = f"Skipped: {path} is provided by the factory and cannot be changed."
        else:
            try:
                out = write_file(path, content)
            except Exception as e:
                out = f"Error: {e}"
        await send({"type": "result", "agent": name, "output": out})
    return intro
