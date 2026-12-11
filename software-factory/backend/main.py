"""Web server: one WebSocket that runs the factory, plus a few simple HTTP endpoints for the files."""
import asyncio
import io
import os
import zipfile

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from agent import WORKSPACE, reset_workspace, safe_path
from factory import run_factory, run_fix

reset_workspace()  # a fresh start: no files left over from an earlier run
app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/files")
def files():
    found = []
    for folder, dirs, names in os.walk(WORKSPACE):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for name in names:
            if not name.startswith("."):
                found.append(os.path.relpath(os.path.join(folder, name), WORKSPACE).replace("\\", "/"))
    return sorted(found)


@app.get("/file")
def read_file(path: str):
    try:
        with open(safe_path(path), encoding="utf-8") as f:
            return {"path": path, "content": f.read()}
    except (ValueError, OSError, UnicodeDecodeError):
        raise HTTPException(400, "This file cannot be shown")


@app.get("/download")
def download():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name in files():
            z.write(os.path.join(WORKSPACE, name), name)
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="project.zip"'})


@app.websocket("/ws")
async def socket(ws: WebSocket):
    await ws.accept()
    task = None  # the factory run that is going on right now

    async def send(event):
        await ws.send_json(event)

    async def run(job):
        try:
            await job
        except asyncio.CancelledError:
            await send({"type": "stopped"})
        except Exception as e:
            await send({"type": "error", "text": str(e)})

    try:
        while True:
            data = await ws.receive_json()
            busy = task is not None and not task.done()
            if data["type"] == "start" and not busy:
                task = asyncio.create_task(run(run_factory(data["text"], send)))
            elif data["type"] == "fix" and not busy:  # try again to fix the project that is in the workspace
                task = asyncio.create_task(run(run_fix(send)))
            elif data["type"] == "stop" and busy:
                task.cancel()
    except WebSocketDisconnect:
        if task:
            task.cancel()
