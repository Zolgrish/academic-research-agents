"""Test cho src/api và phần pipeline báo tiến độ, không gọi LLM, mạng, GPU hay data/ thật"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.update(OTEL_SDK_DISABLED="true", CREWAI_DISABLE_TELEMETRY="true", ANONYMIZED_TELEMETRY="False")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.api.export as export
import src.api.main as main
import src.api.runs as runs
import src.graph.nodes as nodes
import src.graph.workflow as workflow
import src.utils.knowledge_base as kb

TABLE = "|Net|80.21|"
SECRET = "rejected in organization org_123"


def paper(n):
    return {"title": f"Paper {n}", "url": f"https://arxiv.org/pdf/2401.0000{n}", "arxiv_id": f"2401.0000{n}",
            "metadata": {"title": f"Paper {n}", "authors": [f"Author {n}"], "year": 2024, "venue": "arXiv"}}


def analysis(n):
    return {"arxiv_id": f"2401.0000{n}", "paper_type": "research", "metadata": paper(n)["metadata"], "result_tables": TABLE,
            "experimental_setup": {"datasets": [], "baselines": [], "evaluation_metrics": []},
            "critical_analysis": {"limitations": []}}


class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.papers = [paper(n) for n in (1, 2, 3)]
        for n in (1, 2, 3):
            (self.tmp / f"2401.0000{n}_x.md").write_text("Some text of the paper.", encoding="utf-8")

    def graph(self, *names):
        """Graph thật, chỉ gồm các node cần thử."""
        graph = workflow.StateGraph(workflow.ResearchState)
        for name in names:
            graph.add_node(name, getattr(nodes, f"{name}_node"))
        graph.set_entry_point(names[0])
        return graph.compile()

    def reports(self, node, state, stop=None):
        config = {"configurable": {"stop": stop}} if stop else None
        for _, data in self.graph(node).stream(state, config, stream_mode=["custom"]):
            yield data

    def test_each_parsed_paper_is_reported_when_it_is_done(self):
        def download(url):
            path = self.tmp / f"{url[-10:]}_x.pdf"
            if url.endswith("2"):
                return "Error: 404"
            path.write_bytes(b"%PDF")
            return path

        def parse(pdf_path):
            if "00003" in pdf_path:
                raise RuntimeError("broken PDF")
            return Path(pdf_path).with_suffix(".md")
        with patch.object(nodes, "download_pdf_tool", SimpleNamespace(run=download)), \
                patch.object(nodes, "parse_pdf_tool", SimpleNamespace(run=parse)), \
                patch.object(nodes, "markdown_path_for", lambda p: self.tmp / "2401.00001_x.md"):
            done = {d["arxiv_id"]: d["ok"] for d in self.reports("parse", {"search_results": self.papers})}
        self.assertEqual(done, {"2401.00001": True, "2401.00002": False, "2401.00003": False})

    def analyzed(self, stop=None, on_report=lambda: None):
        asked, done = [], []

        def analyze(md_path, topic, metadata):
            asked.append(Path(md_path).name[:10])
            if "00002" in md_path:
                raise RuntimeError("bad JSON")
            return analysis(int(asked[-1][-1]))
        state = {"topic": "rag", "search_results": self.papers, "markdown_paths": [str(p) for p in sorted(self.tmp.glob("*.md"))]}
        with patch.object(nodes, "analyze_with_retry", analyze), patch.object(nodes, "save_paper_to_db"):
            try:
                for d in self.reports("analyze", state, stop):
                    done.append((d["arxiv_id"], d["ok"]))
            except nodes.Stopped:
                done.append("stopped")
        return asked, done

    def test_each_analyzed_paper_is_reported_when_it_is_done(self):
        _, done = self.analyzed()
        self.assertEqual(done, [("2401.00001", True), ("2401.00002", False), ("2401.00003", True)])

    def test_stop_takes_effect_after_the_current_paper(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.analyzed(stop), (["2401.00001"], [("2401.00001", True), "stopped"]))

    def test_fallback_listing_has_no_copied_tables(self):
        with patch.object(nodes, "_write_review", side_effect=RuntimeError(SECRET)), patch.object(nodes, "REPORTS_DIR", self.tmp):
            out = nodes.synthesize_node({"topic": "rag", "analyses": [analysis(1)]})
        self.assertEqual(out["status"], "fallback")
        self.assertIn("Paper 1", out["literature_review"])
        self.assertIn("could not be written", out["literature_review"])
        self.assertNotIn(TABLE, out["literature_review"])

    def test_rag_errors_are_flagged_without_details(self):
        found = [{"metadata": {"title": "A"}, "full_snippet": "A", "similarity": 8.0}]
        with patch.object(kb, "search_knowledge_base", return_value=found), patch("litellm.completion", side_effect=RuntimeError(SECRET)):
            failed = kb.rag_query("why?")
        with patch.object(kb, "search_knowledge_base", return_value=[]):
            empty = kb.rag_query("why?")
        for result in (failed, empty):
            self.assertIs(result["error"], True)
            self.assertNotIn("org_123", result["answer"])


APPROVE = {"is_valid": True, "score": 9, "feedback": "No issues found"}
REJECT = {"is_valid": False, "score": 5, "feedback": "Wrong number in [1]."}
UNKNOWN = {"is_valid": None, "score": None, "feedback": "The critic failed."}


class RunsCase(unittest.TestCase):
    """Chạy graph thật, đúng cách rẽ nhánh thật, với các node giả."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(runs, "RUNS_DIR", Path(tmp.name) / "runs"))
        self.addCleanup(self.wait)

    def wait(self):
        self.assertTrue(runs.gpu.acquire(timeout=10), "lượt chạy không nhả khóa GPU")
        runs.gpu.release()

    def pipeline(self, critiques=(APPROVE,), **replace):
        """Thay cả pipeline; `replace` là {tên node: kết quả, Exception hoặc hàm}."""
        critiques = iter(critiques)

        def critique(state):
            result, count = next(critiques), state["retry_count"]
            again = result["is_valid"] is False and count < nodes.MAX_REVISIONS
            return {"critique_result": result, "retry_count": count + 1, "status": "needs_revision" if again else "completed"}

        def analyze(state):
            for n in (1, 2):
                nodes._paper_done(paper(n)["arxiv_id"], n == 2)
            return {"analyses": [analysis(2)], "status": "completed"}
        fakes = {
            "search": {"search_results": [paper(1), paper(2)], "status": "searched"},
            "parse": {"markdown_paths": ["C:/Users/someone/1.md"], "status": "parsed"},
            "analyze": analyze,
            "synthesize": {"literature_review": "Draft [1]", "report_path": "r.md", "status": "completed"},
            "critique": critique,
            "revise": {"literature_review": "Revised [1]", "status": "revised", "error_message": ""},
            **replace,
        }

        def node(fake):
            def run(state):
                if isinstance(fake, Exception):
                    raise fake
                return fake(state) if callable(fake) else fake
            return run
        with patch.multiple(workflow, **{f"{name}_node": node(fake) for name, fake in fakes.items()}):
            self.enterContext(patch.object(workflow, "research_graph", workflow.build_research_graph()))

    def run_all(self, topic="rag"):
        run_id = runs.start(topic)
        self.wait()
        return run_id, runs.read_events(run_id)

    def finish(self):
        """`outcome` và bước cuối của một lượt chạy trọn vẹn."""
        end = self.run_all()[1][-1]
        self.assertEqual(end["type"], "run_finished")
        return end["data"]["outcome"], end["data"]["step"]


class RunsTest(RunsCase):
    def test_a_revised_run_leaves_the_whole_story(self):
        self.pipeline([REJECT, APPROVE])
        run_id, events = self.run_all("graph rag")
        self.assertEqual([e["id"] for e in events], list(range(1, len(events) + 1)))
        story = [(e["type"], e["data"].get("step")) if e["type"] == "step_started" else e["type"] for e in events]
        self.assertEqual(story, [
            "run_started",
            ("step_started", "search"), "papers_found",
            ("step_started", "parse"),
            ("step_started", "analyze"), "paper_done", "paper_done", "analyses",
            ("step_started", "synthesize"), "draft",
            ("step_started", "critique"), "critique",
            ("step_started", "revise"), "draft",
            ("step_started", "critique"), "critique",
            "run_finished",
        ])
        data = {e["type"]: e["data"] for e in events}
        self.assertEqual(data["run_started"], {"topic": "graph rag"})
        self.assertEqual(data["papers_found"]["papers"][0], {"arxiv_id": "2401.00001", "title": "Paper 1", "authors": ["Author 1"], "year": 2024})
        self.assertEqual(data["paper_done"], {"step": "analyze", "arxiv_id": "2401.00002", "ok": True})
        self.assertEqual([a["arxiv_id"] for a in data["analyses"]["analyses"]], ["2401.00002"])
        self.assertEqual(data["draft"], {"markdown": "Revised [1]", "fallback": False})
        self.assertEqual(data["critique"], APPROVE)
        self.assertEqual(data["run_finished"], {"outcome": "approved", "step": "critique"})
        listed, = runs.list_runs()
        self.assertEqual({k: listed[k] for k in ("id", "topic", "outcome", "score")},
                         {"id": run_id, "topic": "graph rag", "outcome": "approved", "score": 9})

    def test_every_ending_has_its_own_outcome(self):
        failed = lambda status: {"status": status, "error_message": SECRET}
        endings = [
            (("not_approved", "critique"), [REJECT] * 3, {}),
            (("unverified", "critique"), [UNKNOWN], {}),
            (("revision_failed", "revise"), [REJECT], {"revise": {"literature_review": "Draft [1]", **failed("revision_failed")}}),
            (("failed", "search"), [], {"search": {"search_results": [], **failed("search_failed")}}),
            (("failed", "parse"), [], {"parse": {"markdown_paths": [], **failed("parse_failed")}}),
            (("failed", "analyze"), [], {"analyze": {"analyses": [], **failed("analyze_failed")}}),
            # Node ném lỗi: có bài rồi thì bài vẫn xem được
            (("failed", "synthesize"), [], {"synthesize": RuntimeError(SECRET)}),
            (("unverified", "critique"), [], {"critique": RuntimeError(SECRET)}),
        ]
        for expected, critiques, replace in endings:
            with self.subTest(expected), patch("traceback.print_exc"):
                self.pipeline(critiques, **replace)
                self.assertEqual(self.finish(), expected)

    def test_private_details_never_reach_the_log(self):
        self.pipeline([REJECT], synthesize={"literature_review": "Listing", "report_path": "r.md", "status": "fallback", "error_message": SECRET},
                      revise={"literature_review": "Listing", "status": "revision_failed", "error_message": SECRET})
        run_id, events = self.run_all()
        self.assertEqual([e["data"] for e in events if e["type"] == "draft"], [{"markdown": "Listing", "fallback": True}])
        text = (runs.RUNS_DIR / f"{run_id}.jsonl").read_text(encoding="utf-8")
        for private in ("org_123", "80.21", "result_tables", "C:/Users"):
            self.assertNotIn(private, text)

    def held(self, name, result):
        """Node đứng chờ cho tới khi test cho chạy tiếp."""
        started, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def node(state):
            started.set()
            go.wait(10)
            return result
        self.pipeline(**{name: node})
        return started, go

    def test_only_one_run_at_a_time(self):
        started, go = self.held("search", {"search_results": [], "status": "search_failed"})
        first = runs.start("one")
        started.wait(10)
        self.assertIsNone(runs.start("two"))
        self.assertEqual(runs.active, first)
        go.set()
        self.wait()
        self.assertIsNone(runs.active)
        self.assertEqual(len(runs.list_runs()), 1)

    def test_stop_ends_the_run_after_the_current_step(self):
        started, go = self.held("synthesize", {"literature_review": "Draft [1]", "report_path": "r.md", "status": "completed"})
        run_id = runs.start("rag")
        started.wait(10)
        self.assertTrue(runs.stop(run_id))
        go.set()
        self.wait()
        events = runs.read_events(run_id)
        self.assertEqual([e["type"] for e in events[-2:]], ["draft", "run_finished"])
        self.assertEqual(events[-1]["data"], {"outcome": "stopped", "step": "synthesize"})
        self.assertFalse(runs.stop(run_id))

    def test_stop_between_two_papers(self):
        def analyze(state):
            runs.stop(runs.active)
            nodes._paper_done("2401.00001", True)
            self.fail("vẫn chạy tiếp sau khi dừng")
        self.pipeline(analyze=analyze)
        with patch.object(runs, "release_marker_vram") as release:
            self.assertEqual(self.finish(), ("stopped", "analyze"))
        release.assert_called_once()

    def test_stop_does_not_hide_a_verdict_that_came_in_time(self):
        def critique(state):
            runs.stop(runs.active)
            return {"critique_result": APPROVE, "retry_count": 1, "status": "completed"}
        self.pipeline(critique=critique)
        self.assertEqual(self.finish(), ("approved", "critique"))

    def test_a_stopped_run_does_not_stop_the_next_one(self):
        self.test_stop_between_two_papers()
        self.pipeline()
        self.assertEqual(self.finish(), ("approved", "critique"))

    def test_a_run_cut_off_by_a_shutdown_is_interrupted(self):
        self.pipeline()
        run_id, events = self.run_all()
        path = runs.RUNS_DIR / f"{run_id}.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(lines[:5]) + lines[5][:20], encoding="utf-8")  # dòng đầu trống; tắt khi đang ghi dở sự kiện 5
        for _ in range(2):
            again = runs.read_events(run_id)
            self.assertEqual(again[:4], events[:4])
            self.assertEqual([(e["id"], e["type"], e["data"]) for e in again[4:]], [(5, "run_finished", {"outcome": "interrupted", "step": "parse"})])

    def test_listing_runs_while_one_starts_does_not_end_it(self):
        self.pipeline()
        append = runs._append

        def append_then_list(*args):
            append(*args)
            runs.list_runs()
        with patch.object(runs, "_append", append_then_list):
            _, events = self.run_all()
        self.assertEqual([e["data"]["outcome"] for e in events if e["type"] == "run_finished"], ["approved"])

    def test_a_log_that_cannot_be_written_frees_the_gpu(self):
        self.pipeline()
        with patch.object(runs, "_append", side_effect=OSError("disk full")), self.assertRaises(OSError):
            runs.start("rag")
        self.wait()


def sse(response):
    """[(id, event, data)] từ một phản hồi text/event-stream."""
    found = []
    for block in response.text.replace("\r\n", "\n").split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "data" in fields:
            found.append((fields.get("id"), fields.get("event"), json.loads(fields["data"])))
    return found


class ApiTest(RunsCase):
    def setUp(self):
        super().setUp()
        self.api = TestClient(main.app, base_url="http://127.0.0.1:8000")

    def test_a_run_can_be_started_followed_and_listed(self):
        go = threading.Event()
        self.addCleanup(go.set)

        def search(state):
            go.wait(10)
            return {"search_results": [paper(1)], "status": "searched"}
        self.pipeline(search=search)
        started = self.api.post("/api/runs", json={"topic": "  graph rag "})
        self.assertEqual(started.status_code, 201)
        run_id = started.json()["id"]
        self.assertEqual(self.api.get("/api/status").json()["active_run"], run_id)
        # Mở trang lúc đang chạy: theo dõi cho tới khi xong
        threading.Timer(0.5, go.set).start()
        response = self.api.get(f"/api/runs/{run_id}/events")
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        followed = sse(response)
        self.assertEqual([data for _, _, data in followed], runs.read_events(run_id))
        self.assertEqual([id_ for id_, _, _ in followed], [str(n) for n in range(1, len(followed) + 1)])
        self.assertEqual(followed[0][2]["data"], {"topic": "graph rag"})
        self.assertEqual([(r["id"], r["outcome"]) for r in self.api.get("/api/runs").json()], [(run_id, "approved")])
        self.wait()
        self.assertIsNone(self.api.get("/api/status").json()["active_run"])

    def test_reconnecting_continues_after_the_last_event(self):
        self.pipeline()
        run_id, events = self.run_all()
        for last in (4, len(events)):
            response = self.api.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": str(last)})
            self.assertEqual([data["id"] for _, _, data in sse(response)], list(range(last + 1, len(events) + 1)))

    def test_everything_that_needs_the_gpu_waits_for_the_run(self):
        self.pipeline()
        with runs.gpu, patch.object(main, "reset_knowledge_base") as reset, patch.object(main, "rag_query") as rag:
            self.assertEqual(self.api.post("/api/runs", json={"topic": "rag"}).status_code, 409)
            self.assertEqual(self.api.post("/api/ask", json={"question": "why?"}).status_code, 409)
            self.assertEqual(self.api.delete("/api/papers", headers={"Content-Type": "application/json"}).status_code, 409)
        reset.assert_not_called()
        rag.assert_not_called()

    def test_stop(self):
        with patch.object(runs, "active", "20260101_000000_000000"), patch.object(runs, "_stop") as stop:
            self.assertEqual(self.api.post("/api/runs/20250101_000000_000000/stop", json={}).status_code, 409)
            stop.set.assert_not_called()
            self.assertEqual(self.api.post("/api/runs/20260101_000000_000000/stop", json={}).status_code, 202)
            stop.set.assert_called_once()

    def test_bad_requests_are_refused(self):
        self.pipeline()
        cases = [
            (404, "GET", "/api/runs/20260101_000000_000000/events", {}),
            (422, "GET", "/api/runs/..%5Csecret/events", {}),
            (422, "POST", "/api/runs", {"json": {"topic": "   "}}),
            (422, "POST", "/api/runs", {"json": {"topic": "x" * 301}}),
            (422, "POST", "/api/ask", {"json": {"question": "why?", "top_k": 11}}),
            # Trang web khác gọi vào: form không cần hỏi trước, DNS rebinding thì sai Host
            (415, "POST", "/api/runs/20260101_000000_000000/stop", {}),
            (415, "POST", "/api/runs", {"content": '{"topic": "x"}', "headers": {"Content-Type": "text/plain"}}),
            (415, "DELETE", "/api/papers", {}),
            (400, "GET", "/api/runs", {"headers": {"Host": "evil.example"}}),
        ]
        for status, method, url, kwargs in cases:
            with self.subTest(url=url, status=status):
                self.assertEqual(self.api.request(method, url, **kwargs).status_code, status)
        self.assertEqual(runs.list_runs(), [])

    def test_answers_are_streamed(self):
        answer = {"answer": "Graphs help [1].", "sources": [{"number": 1, "title": "A"}], "confidence": 8.0, "error": False}

        def rag_query(question, top_k, on_text):
            self.assertEqual((question, top_k), ("why graphs?", 3))
            on_text("Graphs")
            on_text("Graphs help")
            return answer
        with patch.object(main, "rag_query", rag_query):
            for _ in range(2):  # hỏi tiếp ngay khi vừa có câu trả lời
                response = self.api.post("/api/ask", json={"question": " why graphs? "})
                self.assertEqual([(event, data) for _, event, data in sse(response)], [("text", "Graphs"), ("text", "Graphs help"), ("result", answer)])

    def test_a_crash_while_answering_is_reported_without_details(self):
        with patch.object(main, "rag_query", side_effect=RuntimeError(SECRET)), patch("traceback.print_exc"):
            response = self.api.post("/api/ask", json={"question": "why?"})
        (_, event, data), = sse(response)
        self.assertEqual((event, data["error"], data["sources"]), ("result", True, []))
        self.assertNotIn("org_123", response.text)

    def test_the_library_is_listed_without_copied_tables(self):
        rows = {"ids": ["p1"], "documents": ["Title:\nA"], "metadatas": [
            {"title": "A", "year": 2024, "authors": "X", "paper_type": "research", "novelty_score": 6, "relevance_score": 0, "result_tables": TABLE}]}
        with patch.object(main, "get_chroma_collection", return_value=SimpleNamespace(get=lambda **_: rows)):
            listed = self.api.get("/api/papers")
        self.assertEqual(listed.json(), [{"id": "p1", "document": "Title:\nA", "title": "A", "year": 2024, "authors": "X",
                                          "paper_type": "research", "novelty_score": 6, "relevance_score": 0}])

    def test_deleting_the_library(self):
        for result, status in (((True, "ok"), 204), ((False, f"Lỗi khi xóa: {SECRET}"), 500)):
            with self.subTest(status), patch.object(main, "reset_knowledge_base", return_value=result):
                response = self.api.delete("/api/papers", headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, status)
                self.assertNotIn("org_123", response.text)
            self.wait()


class WebTest(unittest.TestCase):
    def get(self, folder, path):
        app = FastAPI()
        main.serve_web(app, folder)
        return TestClient(app).get(path)

    def test_the_built_page_is_served(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "index.html").write_text("<p>page", encoding="utf-8")
            (Path(tmp) / "app.js").write_text("1", encoding="utf-8")
            self.assertIn("<p>page", self.get(Path(tmp), "/").text)
            # Registry của Windows có thể ghi .js là text/plain, khi đó trình duyệt không chịu chạy
            with patch.dict("mimetypes.types_map", {".js": "text/plain"}):
                self.assertTrue(self.get(Path(tmp), "/app.js").headers["content-type"].startswith("text/javascript"))

    def test_without_a_build_the_page_says_what_to_do(self):
        response = self.get(Path("no/such/folder"), "/")
        self.assertEqual(response.status_code, 503)
        self.assertIn("npm run build", response.text)


class ExportTest(unittest.TestCase):
    ANSWER = {"answer": "Graphs help [1].", "sources": [{"number": 1, "id": "p1", "title": "A"}], "confidence": 8.0, "error": False}
    PAPERS = [{"id": "p1", "document": "Title:\nA", "title": "A"}]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "demo"
        folder = patch.object(runs, "RUNS_DIR", Path(tmp.name) / "runs")
        folder.start()
        self.addCleanup(folder.stop)
        runs.RUNS_DIR.mkdir()
        for run_id, topic in (("20270101_000000_000001", "old"), ("20270101_000000_000002", "new")):
            runs._append(run_id, 1, "run_started", {"topic": topic})
            runs._append(run_id, 2, "run_finished", {"outcome": "approved", "step": "critique"})

    def export(self, ids, answer=None, papers=None):
        with patch.object(export, "rag_query", return_value=answer or self.ANSWER), patch.object(export, "list_papers", return_value=papers or self.PAPERS):
            export.export(ids, ["Why graphs?"], self.out)

    def test_the_chosen_runs_answers_and_papers_are_written(self):
        self.export(["20270101_000000_000001"])
        self.export(["20270101_000000_000002"])  # xuất lại thì bỏ lượt không còn được chọn
        read = lambda name: json.loads((self.out / name).read_text(encoding="utf-8"))
        self.assertEqual([r["topic"] for r in read("runs.json")], ["new"])
        self.assertEqual([f.name for f in (self.out / "runs").iterdir()], ["20270101_000000_000002.jsonl"])
        events = [json.loads(line) for line in (self.out / "runs" / "20270101_000000_000002.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["type"] for e in events], ["run_started", "run_finished"])
        self.assertEqual(read("answers.json"), [{"question": "Why graphs?", "answer": "Graphs help [1].", "sources": self.ANSWER["sources"]}])
        self.assertEqual(read("papers.json"), self.PAPERS)

    def test_nothing_is_written_when_something_private_would_get_out(self):
        for text in (SECRET.replace("org_123", "org_01abc9def"), "key gsk_abc123", "see D:\\data\\x.md", "see C:/Users/me", "see /home/me/x", '"result_tables"'):
            with self.subTest(text), self.assertRaises(SystemExit):
                self.export(["20270101_000000_000001"], papers=[{"id": "p1", "document": text}])
            self.assertFalse(self.out.exists())
        self.export(["20270101_000000_000001"], papers=[{"id": "p1", "document": "https://arxiv.org/abs/1 and ratio 3:/4"}])
        self.assertTrue(self.out.exists())

    def test_a_failed_answer_or_an_unknown_run_stops_the_export(self):
        for ids, answer in ((["20270101_000000_000001"], {**self.ANSWER, "error": True}), (["20200101_000000_000000"], self.ANSWER)):
            with self.subTest(ids), self.assertRaises(SystemExit):
                self.export(ids, answer)
            self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
