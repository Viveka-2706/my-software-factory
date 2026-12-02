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
| 5 | Debugging | test output, requirements, the failing files in full | corrected files | 3000 tokens |
| 6 | Docs | code, test status | `README.md` | 1200 tokens |

**Every agent works the same way:** one model call. The agent answers with its file(s) in a simple
text format (`=== FILE: path ===` ... `=== END FILE ===`) and the factory saves them. No tool calls
are needed, so there is no tool JSON that can break.

After stage 4 the factory runs the tests itself. If they fail, the Debugging agent gets the pytest
output and, for each failing test, decides whether the code or the test is wrong. It returns corrected files and the tests run again, up to 3 rounds. If the tests pass at once,
the debugging stage is skipped.

The agents never talk to each other directly. Each agent hands its work to the next one **through
files in `workspace/`**, so you can open any file and see exactly what each agent produced.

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

- **One minute per stage.** Every stage has a hard limit of 60 seconds (`STAGE_SECONDS` in `factory.py`).
  The whole debugging stage, all rounds together, also gets one minute.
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
