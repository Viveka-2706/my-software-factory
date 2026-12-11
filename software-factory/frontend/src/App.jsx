import { useEffect, useRef, useState } from "react";
import "./App.css";

const API = "http://localhost:8000";
const WS_URL = "ws://localhost:8000/ws";
const STAGE_LIMIT = 60; // seconds per stage (same limit as the backend)
const FIX_ROUNDS = 4; // fix rounds of the debugger (same as the backend)

// The assembly line: the order here is the order the agents work in
const STAGES = [
  { id: "requirements", label: "Requirements", job: "User stories and acceptance criteria" },
  { id: "design", label: "Design", job: "Files, functions and data flow" },
  { id: "coding", label: "Coding", job: "Writes the code from the design" },
  { id: "testing", label: "Testing", job: "Writes and runs pytest tests" },
  { id: "debugging", label: "Debugging", job: "Fixes problems, up to 60s per round", perRound: true },
  { id: "docs", label: "Docs", job: "Writes the README" },
];
const STATUS_TEXT = { waiting: "Waiting", running: "Working", done: "Done", failed: "Failed", skipped: "Not needed" };
const EXAMPLES = [
  "A command-line to-do list manager that saves tasks in a JSON file",
  "A bank account class with deposits, withdrawals and a transaction history",
  "A password strength checker with a score and tips",
  "A unit converter for length, weight and temperature",
];

const idle = () => Object.fromEntries(STAGES.map((s) => [s.id, "waiting"]));
const labelOf = (id) => STAGES.find((s) => s.id === id)?.label || id;
const indexOf = (id) => STAGES.findIndex((s) => s.id === id) + 1;

function formatTime(seconds) {
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

// The last line of the pytest output, for example "3 failed, 9 passed in 0.28s"
function testSummary(output) {
  const lines = output.split("\n").map((l) => l.replace(/=/g, "").trim()).filter(Boolean);
  return lines[lines.length - 1] || "";
}

// What kind of file is it? Used for the small tag and for the order of the list
function fileKind(path) {
  const name = path.split("/").pop();
  if (path.startsWith("docs/")) return "docs";
  if (name === "README.md") return "readme";
  if (name.startsWith("test_")) return "tests";
  if (name === "ui.py") return "helper";
  return "code";
}
const KIND_ORDER = ["readme", "code", "tests", "helper", "docs"];
const sortFiles = (files) =>
  [...files].sort((a, b) => KIND_ORDER.indexOf(fileKind(a)) - KIND_ORDER.indexOf(fileKind(b)) || a.localeCompare(b));

// One line of the activity log
function Entry({ e }) {
  if (e.type === "stage")
    return (
      <h3 className="stage-head">
        <span>{indexOf(e.name)}</span>
        {labelOf(e.name)}
      </h3>
    );
  if (e.type === "tool") {
    const bad = e.output && /^(Error|Skipped)/.test(e.output);
    return (
      <div className={`file-line ${bad ? "bad" : ""}`}>
        <i>{bad ? "!" : "+"}</i>
        <span>
          {e.name === "write_file" ? (bad ? "Not written" : "Wrote") : e.name} <code>{e.info}</code>
          {bad && <em> {e.output}</em>}
        </span>
      </div>
    );
  }
  if (e.type === "say")
    return (
      <div className="say">
        <b>{e.agent === "debugging" ? "Bug found" : labelOf(e.agent)}</b>
        <p>{e.text.replace(/^Bug:\s*/i, "")}</p>
      </div>
    );
  if (e.type === "tests")
    return (
      <div className={`tests ${e.passed ? "pass" : "fail"}`}>
        <div>
          <b>
            Test run {e.attempt + 1}: {e.passed ? "all passed" : "some failed"}
          </b>
          <span>{testSummary(e.output)}</span>
        </div>
        <details>
          <summary>Show pytest output</summary>
          <pre>{e.output}</pre>
        </details>
      </div>
    );
  if (e.type === "error") return <div className="error">{e.text}</div>;
  return <div className="note">{e.text}</div>;
}

// The whole build as plain text: stages, files, debugger notes and the full test output
function buildReport({ request, stages, times, log, result }) {
  const lines = ["SOFTWARE FACTORY REPORT", `Request: ${request}`, ""];
  STAGES.forEach((s, i) => {
    const t = times[s.id];
    const secs = t?.start && t?.end ? Math.round((t.end - t.start) / 1000) : null;
    lines.push(`${i + 1}. ${s.label}: ${stages[s.id]}${secs !== null ? ` (${secs}s)` : ""}`);
  });
  if (result) lines.push("", `Result: ${result.passed ? "all checks passed" : "STILL FAILING"}`);
  if (result?.problems) lines.push("Still wrong:", result.problems);
  lines.push("", "ACTIVITY");
  log.forEach((e) => {
    if (e.type === "stage") lines.push("", `== ${indexOf(e.name)}. ${labelOf(e.name)} ==`);
    else if (e.type === "tool") lines.push(`wrote ${e.info}${/^(Error|Skipped)/.test(e.output || "") ? ` -> ${e.output}` : ""}`);
    else if (e.type === "say") lines.push(`${e.agent === "debugging" ? "Bug found" : e.agent}: ${e.text}`);
    else if (e.type === "tests") lines.push(`TEST RUN ${e.attempt + 1}: ${e.passed ? "passed" : "FAILED"}`, e.output, "");
    else lines.push(`${e.type === "error" ? "ERROR: " : "note: "}${e.text}`);
  });
  return lines.join("\n");
}

// A small button that copies some text
function CopyButton({ text, label = "Copy" }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard not available */
    }
  }
  return (
    <button className="copy" onClick={copy}>
      {copied ? "Copied" : label}
    </button>
  );
}

// A pop-up that shows one file, with line numbers
function FileModal({ file, onClose }) {
  const lines = file.content.replace(/\n$/, "").split("\n");

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={file.path} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>{file.path}</strong>
          <span>{lines.length} lines</span>
          <CopyButton text={file.content} />
          <button className="close" autoFocus onClick={onClose}>Close</button>
        </div>
        <div className="code">
          {lines.map((line, i) => (
            <div className="line" key={i}>
              <span className="no">{i + 1}</span>
              <span className="txt">{line || " "}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [text, setText] = useState("");
  const [connected, setConnected] = useState(false);
  const [running, setRunning] = useState(false);
  const [stages, setStages] = useState(idle());
  const [times, setTimes] = useState({}); // { stageId: { start, end } } in milliseconds
  const [waits, setWaits] = useState({}); // { stageId: milliseconds spent waiting for Groq's rate limit }
  const currentStage = useRef(null);
  const [now, setNow] = useState(Date.now());
  const [log, setLog] = useState([]);
  const [files, setFiles] = useState([]);
  const [open, setOpen] = useState(null); // the file shown in the pop-up: { path, content }
  const [result, setResult] = useState(null);
  const ws = useRef(null);
  const logBox = useRef(null);
  const startedAt = useRef(null); // when the current build started (read inside the WebSocket callback)

  async function loadFiles() {
    try {
      const r = await fetch(`${API}/files`);
      setFiles(await r.json());
    } catch {
      /* backend not running yet */
    }
  }

  async function openFile(path) {
    const r = await fetch(`${API}/file?path=${encodeURIComponent(path)}`);
    if (r.ok) setOpen(await r.json());
  }

  // Every message from the backend arrives here
  function handle(ev) {
    const t = Date.now();
    if (ev.type === "start") {
      setStages(idle());
      setTimes({});
      setWaits({});
      currentStage.current = null;
      setLog([]);
      setResult(null);
      setOpen(null);
      startedAt.current = t;
      setRunning(true);
    } else if (ev.type === "fix_start") {
      // "Try fixing again": keep the log and the files, run the debugging stage once more
      setRunning(true);
      setResult(null);
      setTimes((prev) => ({ ...prev, debugging: undefined }));
      setWaits((w) => ({ ...w, debugging: 0 }));
      setLog((l) => [...l, { type: "note", text: "Trying to fix the project again..." }]);
    } else if (ev.type === "stage") {
      setStages((s) => ({ ...s, [ev.name]: ev.status }));
      setTimes((prev) => {
        const start = prev[ev.name]?.start ?? t;
        return { ...prev, [ev.name]: ev.status === "running" ? { start } : { start, end: t } };
      });
      if (ev.status === "running") {
        currentStage.current = ev.name;
        setLog((l) => [...l, { type: "stage", name: ev.name }]);
      }
    } else if (ev.type === "files") {
      loadFiles();
    } else if (ev.type === "result") {
      // attach the result to the file line it belongs to
      setLog((l) => {
        const copy = [...l];
        for (let i = copy.length - 1; i >= 0; i--) {
          if (copy[i].type === "tool" && copy[i].output === undefined) {
            copy[i] = { ...copy[i], output: ev.output };
            break;
          }
        }
        return copy;
      });
    } else if (ev.type === "done") {
      setRunning(false);
      setResult({ ...ev, seconds: Math.round((t - (startedAt.current ?? t)) / 1000) });
      loadFiles();
    } else if (ev.type === "stopped") {
      setRunning(false);
      setStages((s) => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v === "running" ? "waiting" : v])));
      setLog((l) => [...l, { type: "note", text: "Stopped." }]);
    } else if (ev.type === "note" && /Waiting (\d+) seconds/.test(ev.text)) {
      // time spent waiting for Groq is not the agent's work time: show it separately
      const id = currentStage.current;
      const ms = Number(ev.text.match(/Waiting (\d+) seconds/)[1]) * 1000;
      if (id) setWaits((w) => ({ ...w, [id]: (w[id] || 0) + ms }));
      setLog((l) => [...l, ev]);
    } else if (ev.type === "note" && ev.text.endsWith("agent is working...")) {
      // the stage heading already says this
    } else {
      if (ev.type === "error") {
        setRunning(false);
        setStages((s) => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v === "running" ? "failed" : v])));
        setTimes((prev) =>
          Object.fromEntries(Object.entries(prev).map(([k, v]) => [k, v.end ? v : { ...v, end: t }]))
        );
      }
      setLog((l) => [...l, ev]);
    }
  }

  // Connect to the backend (and reconnect if it restarts)
  useEffect(() => {
    let socket, timer;
    let closed = false;
    function connect() {
      socket = new WebSocket(WS_URL);
      ws.current = socket;
      socket.onopen = () => {
        setConnected(true);
        setStages(idle());
        setTimes({});
        setLog([]);
        setFiles([]);
        setOpen(null);
        setResult(null);
        setRunning(false);
      };
      socket.onmessage = (m) => handle(JSON.parse(m.data));
      socket.onclose = () => {
        setConnected(false);
        if (!closed) timer = setTimeout(connect, 2000);
      };
    }
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket.close();
    };
  }, []);

  // A clock that ticks while a build is running (for the stage timers)
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [running]);

  // Keep the newest log line in view
  useEffect(() => {
    if (logBox.current) logBox.current.scrollTop = logBox.current.scrollHeight;
  }, [log]);

  function start() {
    if (!text.trim() || running || !connected) return;
    ws.current.send(JSON.stringify({ type: "start", text: text.trim() }));
  }

  function fix() {
    if (!running && connected) ws.current.send(JSON.stringify({ type: "fix" }));
  }

  function stop() {
    ws.current.send(JSON.stringify({ type: "stop" }));
  }

  const seconds = (id) => {
    const t = times[id];
    return t?.start ? Math.max(0, Math.round(((t.end ?? now) - t.start - (waits[id] || 0)) / 1000)) : null;
  };
  const finished = STAGES.filter((s) => ["done", "skipped", "failed"].includes(stages[s.id])).length;
  const building = running || finished > 0;

  return (
    <div className="app">
      <header>
        <i className="mark" />
        <h1>Software Factory</h1>
        <p>Describe a small program. Six AI agents plan, build, test, fix and document it.</p>
        <span className={`conn ${connected ? "on" : "off"}`}>
          {connected ? "Backend connected" : "Backend not reachable. Start it on port 8000."}
        </span>
      </header>

      <section className="request">
        <textarea
          rows={2}
          value={text}
          disabled={running}
          placeholder="What should the factory build? For example: a student management system"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              start();
            }
          }}
        />
        {running ? (
          <button className="stop" onClick={stop}>Stop</button>
        ) : (
          <button className="go" onClick={start} disabled={!text.trim() || !connected}>Build project</button>
        )}
        <div className="examples">
          <span>Try:</span>
          {EXAMPLES.map((ex) => (
            <button key={ex} disabled={running} onClick={() => setText(ex)}>{ex}</button>
          ))}
        </div>
      </section>

      {building && (
        <div className="overall" aria-label="Progress">
          <div className="bar"><i style={{ width: `${(finished / STAGES.length) * 100}%` }} /></div>
          <span>{finished} of {STAGES.length} stages complete</span>
        </div>
      )}

      <ol className="belt">
        {STAGES.map((s, i) => {
          const status = stages[s.id];
          const secs = seconds(s.id);
          const limited = !s.perRound; // the debugger gets a minute per fix round, not for the whole stage
          const late = limited && status === "running" && secs > 45;
          return (
            <li key={s.id} className={`station ${status}`}>
              <i className="stripe" />
              <span className="num">{i + 1}</span>
              <strong>{s.label}</strong>
              <small>{s.job}</small>
              <div className="foot">
                <em>{STATUS_TEXT[status]}</em>
                {secs !== null && status !== "skipped" && (
                  <span className={`time ${late ? "late" : ""}`}>
                    {formatTime(secs)}
                    {status === "running" && limited ? ` / ${STAGE_LIMIT}s` : ""}
                    {waits[s.id] ? <small title="Time spent waiting for Groq's rate limit (not counted)"> +{Math.round(waits[s.id] / 1000)}s wait</small> : null}
                  </span>
                )}
              </div>
              {status === "running" && limited && (
                <div className={`meter ${late ? "late" : ""}`}>
                  <i style={{ width: `${Math.min(100, (secs / STAGE_LIMIT) * 100)}%` }} />
                </div>
              )}
            </li>
          );
        })}
      </ol>

      {result && (
        <div className={`banner ${result.passed ? "pass" : "fail"}`}>
          <span>
            {result.passed
              ? "Project built and all tests pass."
              : "Project built, but some tests still fail. Check the debugging output."}
            <small> Built in {formatTime(result.seconds)}.</small>
          </span>
          <a href={`${API}/download`}>Download project (.zip)</a>
        </div>
      )}

      {result && !result.passed && result.problems && (
        <section className="problems">
          <h2>What is still wrong</h2>
          <pre>{result.problems}</pre>
          <div className="problem-actions">
            <button className="go" onClick={fix} disabled={running}>Try fixing again</button>
            <span>The debugger gets {FIX_ROUNDS} more rounds on this same project. Nothing is rebuilt.</span>
          </div>
          <p>Press <b>Copy log</b> in the Activity panel to copy the whole report, including the debugger's notes.</p>
        </section>
      )}

      {result?.run && (
        <section className="howto">
          <h2>How to run this project</h2>
          <ol>
            {result.run.map((step, i) => (
              <li key={i}>
                {step.text}
                {step.command && (
                  <div className="cmd">
                    <code>{step.command}</code>
                    <CopyButton text={step.command} />
                  </div>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}

      <main>
        <section className="panel">
          <div className="panel-head">
            <h2>Activity</h2>
            {log.length > 0 && (
              <CopyButton label="Copy log" text={buildReport({ request: text, stages, times, log, result })} />
            )}
          </div>
          <div className="log" ref={logBox}>
            {log.length === 0 && (
              <div className="empty-state">
                <p>Nothing has been built yet. Describe a program above and press <b>Build project</b>.</p>
                <ol>
                  {STAGES.map((s) => (
                    <li key={s.id}><b>{s.label}</b> {s.job.toLowerCase()}</li>
                  ))}
                </ol>
              </div>
            )}
            {log.map((e, i) => (
              <Entry key={i} e={e} />
            ))}
          </div>
        </section>

        <section className="panel">
          <h2>Project files</h2>
          {files.length > 0 && <p className="hint">Click a file to open it.</p>}
          <div className="files">
            {files.length === 0 && <p className="empty">The generated files will appear here.</p>}
            {sortFiles(files).map((f) => (
              <button key={f} onClick={() => openFile(f)}>
                <span>{f}</span>
                <em className={`kind kind-${fileKind(f)}`}>{fileKind(f)}</em>
              </button>
            ))}
          </div>
        </section>
      </main>

      {open && <FileModal file={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
