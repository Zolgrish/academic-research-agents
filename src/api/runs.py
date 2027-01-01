"""Chạy pipeline ở nền. Mỗi lượt là một file .jsonl trong RUNS_DIR, mỗi dòng một sự kiện {id, at, type, data}."""
import json
import threading
import traceback
from datetime import datetime
from pathlib import Path

from src.graph import workflow
from src.graph.nodes import Stopped
from src.tools.pdf_parser_tool import release_marker_vram

RUNS_DIR = Path("data/runs")

# Chỉ có một GPU: lượt chạy, câu hỏi và việc xóa kho paper không được chồng lên nhau
gpu = threading.Lock()
active: str | None = None
_stop = threading.Event()


def _path(run_id: str) -> Path:
    return RUNS_DIR / f"{run_id}.jsonl"


def _append(run_id: str, event_id: int, type_: str, data: dict) -> None:
    event = {"id": event_id, "at": datetime.now().astimezone().isoformat(timespec="milliseconds"), "type": type_, "data": data}
    # Xuống dòng ở đầu, để sự kiện không dính vào một dòng ghi dở khi server tắt đột ngột
    with open(_path(run_id), "a", encoding="utf-8", newline="\n") as f:
        f.write("\n" + json.dumps(event, ensure_ascii=False))


def start(topic: str) -> str | None:
    """Bắt đầu một lượt chạy và trả về mã của nó, hoặc None khi GPU đang bận."""
    global active
    if not gpu.acquire(blocking=False):
        return None
    try:
        run_id = f"{datetime.now():%Y%m%d_%H%M%S_%f}"
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        _stop.clear()
        active = run_id  # trước khi ghi, nếu không read_events tưởng lượt này đã chết
        _append(run_id, 1, "run_started", {"topic": topic})
        threading.Thread(target=_work, args=(run_id, topic), daemon=True).start()
    except BaseException:
        active = None
        gpu.release()
        raise
    return run_id


def stop(run_id: str) -> bool:
    """Xin dừng: có tác dụng sau khi xong paper hoặc bước hiện tại."""
    if run_id != active:
        return False
    _stop.set()
    return True


def _work(run_id: str, topic: str) -> None:
    global active
    last_id, step, outcome = 1, None, None

    def emit(type_, **data):
        nonlocal last_id
        last_id += 1
        _append(run_id, last_id, type_, data)

    try:
        try:
            state = {"topic": topic, "search_results": [], "markdown_paths": [], "analyses": [], "literature_review": "",
                     "critique_result": None, "retry_count": 0, "status": "", "error_message": ""}
            for mode, data in workflow.research_graph.stream(
                    state, {"configurable": {"stop": _stop}}, stream_mode=["tasks", "custom", "updates"]):
                if mode == "tasks":
                    if "input" in data:  # không có "input" là báo bước đã xong, "updates" đã báo rồi
                        step = data["name"]
                        emit("step_started", step=step)
                elif mode == "custom":
                    emit("paper_done", step=step, **data)
                else:
                    update = data[step]
                    _emit_result(emit, step, update)
                    outcome = _outcome(step, update)
                    if _stop.is_set() and not outcome:
                        raise Stopped
        except Stopped:
            outcome = "stopped"
            release_marker_vram()  # dừng giữa parse_node thì node chưa kịp trả VRAM
        except Exception:
            traceback.print_exc()
            # Critic hỏng thì bài viết vẫn còn, chỉ là chưa được kiểm chứng
            outcome = "unverified" if step == "critique" else "failed"
        emit("run_finished", outcome=outcome, step=step)
    finally:
        active = None
        gpu.release()


def _emit_result(emit, step: str, update: dict) -> None:
    """Chỉ ghi những gì FE cần: error_message có thể chứa mã tổ chức Groq, result_tables chép nguyên từ paper."""
    if step == "search" and update["search_results"]:
        emit("papers_found", papers=[
            {"arxiv_id": p["arxiv_id"], "title": p.get("title"), **{k: (p.get("metadata") or {}).get(k) for k in ("authors", "year")}}
            for p in update["search_results"]
        ])
    elif step == "analyze" and update["analyses"]:
        emit("analyses", analyses=[{k: v for k, v in a.items() if k != "result_tables"} for a in update["analyses"]])
    elif step in ("synthesize", "revise") and update["status"] != "revision_failed":
        emit("draft", markdown=update["literature_review"], fallback=update["status"] == "fallback")
    elif step == "critique":
        emit("critique", **update["critique_result"])


def _outcome(step: str, update: dict) -> str | None:
    """Kết quả của cả lượt nếu bước này là bước cuối, ngược lại là None."""
    status = update["status"]
    if status == "revision_failed":
        return status
    if status.endswith("_failed"):
        return "failed"
    if step == "critique" and status != "needs_revision":
        return {True: "approved", False: "not_approved"}.get(update["critique_result"]["is_valid"], "unverified")
    return None


def read_events(run_id: str) -> list[dict]:
    """Mọi sự kiện đã ghi. Lượt dang dở mà không còn chạy được ghi thêm `interrupted`."""
    running = run_id == active  # xem trước khi đọc: lượt chạy có thể xong ngay sau khi đọc
    events = []
    with open(_path(run_id), encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:  # dòng trống hoặc ghi dở
                continue
    if events and not running and events[-1]["type"] != "run_finished":
        step = next((e["data"]["step"] for e in reversed(events) if e["type"] == "step_started"), None)
        _append(run_id, events[-1]["id"] + 1, "run_finished", {"outcome": "interrupted", "step": step})
        return read_events(run_id)
    return events


def list_runs() -> list[dict]:
    """Các lượt chạy, mới nhất trước. shortcut: đọc hết mọi file, có vài trăm lượt thì nên lưu danh sách riêng."""
    listed = []
    for path in sorted(RUNS_DIR.glob("*.jsonl"), reverse=True):
        if events := read_events(path.stem):
            data = {e["type"]: e["data"] for e in events}  # sự kiện sau đè sự kiện trước
            listed.append({
                "id": path.stem, "topic": data["run_started"]["topic"], "at": events[0]["at"],
                "outcome": data.get("run_finished", {}).get("outcome"), "score": data.get("critique", {}).get("score"),
            })
    return listed
