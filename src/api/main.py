"""API cho giao diện web. Chạy: python -m src.api.main"""
import asyncio
import mimetypes
import queue
import sys
import threading
import traceback
from pathlib import Path as FilePath
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from src.api import runs
from src.utils.knowledge_base import get_chroma_collection, rag_query, reset_knowledge_base
from src.utils.llm_config import get_llm


def require_json(request: Request) -> None:
    """Trình duyệt phải hỏi trước khi gửi JSON sang trang khác, nên trang web lạ không gọi lén được API này."""
    if request.method not in ("GET", "HEAD") and not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "Send application/json.")


app = FastAPI(title="Academic Research Agents", dependencies=[Depends(require_json)])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

BUSY = HTTPException(409, "The GPU is busy with a run or another question.")


class NewRun(BaseModel):
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    top_k: Annotated[int, Field(ge=1, le=10)] = 3


RunId = Annotated[str, Path(pattern=r"^[0-9]{8}_[0-9]{6}_[0-9]{6}$")]


@app.get("/api/status")
def status() -> dict:
    return {"active_run": runs.active, "models": {tier: get_llm(tier).model for tier in ("primary", "creative", "critic")}}


@app.post("/api/runs", status_code=201)
def start_run(body: NewRun) -> dict:
    if not (run_id := runs.start(body.topic)):
        raise BUSY
    return {"id": run_id}


@app.get("/api/runs")
def list_runs() -> list[dict]:
    return runs.list_runs()


@app.post("/api/runs/{run_id}/stop", status_code=202)
def stop_run(run_id: RunId) -> None:
    if not runs.stop(run_id):
        raise HTTPException(409, "This run is not running.")


def existing_run(run_id: RunId) -> str:
    # Kiểm tra ở đây, vì khi luồng SSE đã mở thì không đổi được mã lỗi nữa
    try:
        runs.read_events(run_id)
    except FileNotFoundError:
        raise HTTPException(404, "No such run.")
    return run_id


@app.get("/api/runs/{run_id}/events", response_class=EventSourceResponse)
async def run_events(run_id: Annotated[str, Depends(existing_run)], last_event_id: Annotated[int, Header(ge=0)] = 0):
    while True:
        events = runs.read_events(run_id)
        for event in events:
            if event["id"] > last_event_id:
                yield ServerSentEvent(id=str(event["id"]), data=event)
                last_event_id = event["id"]
        if events[-1]["type"] == "run_finished":
            return
        await asyncio.sleep(0.3)


def answering(body: Question) -> queue.SimpleQueue:
    if not runs.gpu.acquire(blocking=False):
        raise BUSY
    out = queue.SimpleQueue()

    def work():
        try:
            result = rag_query(body.question, top_k=body.top_k, on_text=lambda text: out.put(("text", text)))
        except Exception:
            traceback.print_exc()
            result = {"answer": "The question could not be answered. The terminal window has the details.",
                      "sources": [], "confidence": 0.0, "error": True}
        finally:
            runs.gpu.release()  # nhả khi model viết xong, kể cả khi người hỏi đã đóng trang
        out.put(("result", result))
    threading.Thread(target=work, daemon=True).start()
    return out


@app.post("/api/ask", response_class=EventSourceResponse)
def ask(out: Annotated[queue.SimpleQueue, Depends(answering)]):
    event = None
    while event != "result":
        event, data = out.get()
        yield ServerSentEvent(event=event, data=data)


@app.get("/api/papers")
def list_papers() -> list[dict]:
    rows = get_chroma_collection().get(include=["documents", "metadatas"])
    return [
        {"id": id_, "document": document, **{k: v for k, v in metadata.items() if k != "result_tables"}}
        for id_, document, metadata in zip(rows["ids"], rows["documents"], rows["metadatas"])
    ]


@app.delete("/api/papers", status_code=204)
def delete_papers() -> None:
    if not runs.gpu.acquire(blocking=False):
        raise BUSY
    try:
        deleted, message = reset_knowledge_base()
    finally:
        runs.gpu.release()
    if not deleted:
        print(message)
        raise HTTPException(500, "The library could not be deleted. The terminal window has the details.")


def serve_web(app: FastAPI, folder: FilePath) -> None:
    """Phục vụ giao diện đã build. Gọi sau khi khai báo mọi đường dẫn /api."""
    mimetypes.add_type("text/javascript", ".js")  # registry của Windows có thể ghi là text/plain, trình duyệt sẽ không chạy
    if folder.is_dir():
        app.mount("/", StaticFiles(directory=folder, html=True))
    else:
        @app.get("/", include_in_schema=False)
        def not_built() -> PlainTextResponse:
            return PlainTextResponse("The web page is not built yet. In the web folder, run: npm install, then npm run build. Then restart this server.", 503)


serve_web(app, FilePath(__file__).resolve().parents[2] / "web" / "dist")


if __name__ == "__main__":
    # Pipeline in emoji và tiếng Việt: bảng mã mặc định của Windows sẽ làm node dừng vì UnicodeEncodeError
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    # Trang đang mở giữ kết nối SSE, không đặt hạn thì Ctrl+C chờ mãi
    uvicorn.run(app, host="127.0.0.1", port=8000, timeout_graceful_shutdown=2)
