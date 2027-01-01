"""Xuất bản ghi cho bản demo tĩnh. Chạy: python -m src.api.export --runs ID... --ask "câu hỏi"... --out web/demo"""
import argparse
import json
import re
import sys
from pathlib import Path

from src.api import runs
from src.api.main import list_papers
from src.utils.knowledge_base import rag_query

# Bản demo ai cũng xem được: bảng chép từ paper, đường dẫn trên máy, khóa và mã tổ chức của Groq không được lọt ra
PRIVATE = re.compile(r"result_tables|(?<![A-Za-z0-9])[A-Za-z]:[\\/]|/(?:home|Users)/\w|gsk_\w|org_\w{6}")


def export(run_ids: list[str], questions: list[str], out: Path) -> None:
    listed = {run["id"]: run for run in runs.list_runs()}
    if missing := [run_id for run_id in run_ids if run_id not in listed]:
        sys.exit(f"Không có lượt chạy: {', '.join(missing)}")

    answers = []
    for question in questions:
        result = rag_query(question)
        if result["error"]:
            sys.exit(f"Không trả lời được: {question}")
        answers.append({"question": question, "answer": result["answer"], "sources": result["sources"]})

    line = lambda value: json.dumps(value, ensure_ascii=False)
    files = {f"runs/{run_id}.jsonl": "\n".join(map(line, runs.read_events(run_id))) for run_id in run_ids}
    files |= {"runs.json": line([listed[run_id] for run_id in run_ids]), "answers.json": line(answers), "papers.json": line(list_papers())}

    # Kiểm tra hết rồi mới ghi, để không có bản xuất dở dang
    for name, text in files.items():
        if found := PRIVATE.search(text):
            sys.exit(f"Dừng, chưa ghi gì: {name} có chỗ không được công khai: {text[max(0, found.start() - 60):found.end() + 20]!r}")

    (out / "runs").mkdir(parents=True, exist_ok=True)
    for old in (out / "runs").glob("*.jsonl"):
        old.unlink()
    for name, text in files.items():
        (out / name).write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"Đã xuất {len(run_ids)} lượt và {len(answers)} câu trả lời vào {out}. Đọc lại trước khi đưa lên mạng.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="+", required=True, help="mã lượt chạy, theo thứ tự muốn hiện")
    parser.add_argument("--ask", nargs="+", default=[], help="câu hỏi cho trang Ask, mỗi câu hỏi thật một lần")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    export(args.runs, args.ask, args.out)
