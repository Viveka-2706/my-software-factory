# Software Factory

An agentic software factory: you describe a small program, and six AI agents build it together,
one stage of the software development lifecycle (SDLC) after another. A React dashboard shows the
assembly line live. The backend is Python (FastAPI) and the model is served by Groq.

This project extends Project 1 (the AI coding agent). The same agent loop and the same tools are used,
but now several agents with different jobs work as a team.

## How to run (Windows)

You need Python 3.10+, Node.js 18+ and a Groq API key.

**1. Backend** (first terminal)

```cmd
cd backend
pip install -r requirements.txt
copy .env.example .env
```

Open `backend\.env`, paste your Groq key, then start the server:

```cmd
uvicorn main:app --port 8000
```

**2. Frontend** (second terminal)

```cmd
cd frontend
npm install
npm run dev
```

Open http://localhost:5173, type what you want built (or click an example) and press **Build project**.

If the model name is rejected, set `GROQ_MODEL=` in `.env` to a model your key can use.

## The assembly line

| # | Agent | Gets in its task | Produces | Longest answer |
| - | --- | --- | --- | --- |
| 1 | Requirements | your request | `docs/requirements.md` | 800 tokens |
| 2 | Design | requirements | `docs/design.md` | 1200 tokens |
| 3 | Coding | requirements, design | the source code (`main.py` uses `ui.py`) | 3500 tokens |
| 4 | Testing | requirements, code (not `main.py`) | `test_main_logic.py` | 2200 tokens |
| 5 | Debugging | check output, requirements, the files involved in full | corrected files | 3000 tokens |
| 6 | Docs | code, test status | `README.md` | 1200 tokens |

**Every agent works the same way:** one model call. The agent answers with its file(s) in a simple
text format (`=== FILE: path ===` ... `=== END FILE ===`) and the factory saves them. No tool calls
are needed, so there is no tool JSON that can break.

After stage 4 the factory checks the project itself, with no model needed:

1. It runs the tests (`pytest`).
2. If they pass, it **starts `main.py` like a user would**, with typed answers for the first three menu
   options, and looks for a crash. The tests do not cover `main.py`, so this finds mistakes such as
   calling a method that does not exist. It runs in a temporary copy, so it leaves no files behind.

If either check fails, the Debugging agent gets the output. For a failing test it decides whether the code
or the test is wrong, and for a crash it fixes `main.py` or adds the missing method. It returns corrected
files and the checks run again, up to 4 rounds. If everything passes at once, the debugging stage is skipped.

The agents never talk to each other directly. Each agent hands its work to the next one **through
files in `workspace/`**, so you can open any file and see exactly what each agent produced.

## What keeps the debugger reliable (for every project)

- **It always sees the problem and the code.** It gets one list of *all* failing tests first, then the
  details, and the files involved shown in full. Small files stay complete and the space they do not need
  goes to bigger files.
- **Every Python file an agent returns is checked for syntax errors** before it is saved. A broken file is
  never saved: the agent is asked again with the exact line and message.
- **It cannot delete tests to make them pass.** An answer with fewer tests is rejected and asked again.
- **It thinks harder than the other agents** (`reasoning_effort` medium instead of low), because finding a bug is the hardest job.
- **It remembers its earlier rounds** and is told to try something different if the problem is not solved.
- **It cannot make a mess:** files must be in the project root, `ui.py` cannot be changed, and no new
  folders or packages are accepted.
- **Two checks decide success:** the tests, and a run of `main.py` with typed answers.

## When a build still ends with problems

- The dashboard shows **What is still wrong** (the failing tests and the first details) right under the banner.
- **Try fixing again** gives the debugger another set of rounds on the same project. Nothing is rebuilt:
  the requirements, design, code and tests stay as they are.
- **Copy log** (in the Activity panel) copies a plain-text report of the whole build: stages, the debugger's
  "Bug found" notes, the full pytest output and any Groq waiting. Paste it when asking for help.

## The dashboard

- A live timer and a one-minute meter on the stage that is working, and an overall progress bar.
- The activity log is grouped by stage. Test runs show their counts (for example "3 failed, 9 passed"),
  and the debugger's "Bug found" explanation is highlighted.
- File tags (code, tests, docs, helper), a pop-up viewer with line numbers, and Copy buttons for the run commands.
- A light and a dark theme that follow your system setting.

## Neat output in every project

The factory puts a ready-made, tested helper called `ui.py` into every project (`backend/ui_template.py`).
It gives every generated program the same clean look in the command prompt:

- a plain title, numbered menus and one labelled prompt for each value (no typed commands with many words)
- simple spaced columns for lists, one sentence per line for tips and advice (long text wraps, it is never cut),
  and aligned "label : value" lines for results. No boxes.
- `[OK]`, `[ERROR]` and `[INFO]` messages, and a friendly "Goodbye!" (Ctrl+C never shows an error)

The agents must use `ui.py` for all screen input and output, and they are not allowed to change it
(the factory refuses to overwrite it). The logic lives in separate modules that never print,
so `main.py` is the only "screen". To change the look of all projects, edit `ui_template.py`.

## Why it is fast

- **One minute per stage.** Every stage has a hard limit of 60 seconds of work (`STAGE_SECONDS` in `factory.py`).
  Time spent waiting for Groq's rate limit is shown separately (for example `+25s wait`) and is **not** counted,
  because that wait is not the agent's fault.
  Each debugging fix round gets its own minute (up to 4 rounds, and only when something fails).
- **Short answers.** Each agent has a limit for the length of its answer (`max_tokens` in `agents.py`)
  and is told to keep files small (under about 60 lines).
- **Short tasks.** Each agent only gets what it needs, and long files are cut (see `factory.py`).
  Groq's free tier allows 8000 tokens per minute, so fewer tokens means less waiting.
- **Low reasoning effort** for `gpt-oss` models.

## How it works

```
Browser (React)  <--WebSocket-->  main.py  -->  factory.py (the assembly line)
                                                    |
                                                    +--> agents.py  (the 6 prompts and answer limits)
                                                    +--> agent.py   (model call, file writer, pytest runner)
                                                             |
                                                             +--> Groq model
```

- `agent.py` has the file helpers (limited to `workspace/`), the model call with retry, and `generate`,
  which asks the model and saves the files from its answer.
- `agents.py` defines the six agents. An agent is only a system prompt and an answer limit.
- `factory.py` runs the agents in order, runs the tests, and contains the debug loop and the time limits.
- `main.py` is the web server: one WebSocket that streams events, and a few HTTP endpoints for the files.

## Folder layout

```
software-factory/
├── backend/      agent.py, agents.py, factory.py, main.py, ui_template.py
├── frontend/     React app (Vite)
└── workspace/    the generated project appears here (the agents can only touch this folder)
```

## Good to know

- The generated projects are small Python programs that use only the standard library, tested with pytest.
- **A flat, simple structure.** Every `.py` file sits directly in the project root: no folders, no packages.
  If an agent puts a file in a folder, the factory refuses it and asks again. This matters because the
  agents only get to see the files in the root, so a hidden folder would hide the code from the tester.
- **Easy to test by design.** The logic is a class whose constructor takes an optional file path
  (`None` = keep the data in memory). `main.py` passes a file name only if the program must remember
  its data, and the tests create a fresh in-memory object for every test and use only public names.
- The agents have no shell access at all: they can only write files inside `workspace/`.
  The factory itself runs `pytest`.
- When a build finishes, a **How to run this project** card shows the exact commands. Click any file in the list to read it in a pop-up.
- `workspace/` is emptied when the backend starts and at the start of every build. Use **Download project** first if you want to keep a result.
- Free Groq plans have rate limits. The agent waits and retries when it hits one. If a stage needs more
  than a minute, the build stops with a clear message: wait a minute and press **Build project** again.

## Ideas to extend it

- A Reviewer agent (you already built one in Project 1) that checks the code after the tests pass.
- Let the user choose the language or framework.
- Save every build in its own folder and show a history.

## Push to GitHub

`.gitignore` already keeps `.env`, `node_modules/` and generated files out of Git.

```cmd
git init
git add .
git commit -m "Agentic software factory"
git branch -M main
git remote add origin https://github.com/your-username/software-factory.git
git push -u origin main
```
