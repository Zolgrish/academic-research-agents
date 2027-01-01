"""Chạy: python -m unittest discover tests   (không gọi LLM, mạng hay DB thật)"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.update(OTEL_SDK_DISABLED="true", CREWAI_DISABLE_TELEMETRY="true", ANONYMIZED_TELEMETRY="False")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chromadb
import httpx
import streamlit as st
from chromadb.api.types import EmbeddingFunction
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

import crewai.events.listeners.tracing.utils as crewai_tracing

import src.graph.nodes as nodes
from src.agents.analyzer_agent import create_analyzer_agent
import src.graph.workflow as workflow
import src.tools.duckduckgo_tool as search_tool
import src.tools.paper_reader_tool as reader
import src.tools.pdf_parser_tool as pdf_tool
import src.utils.knowledge_base as kb
from src.utils.llm_config import get_llm


def fake_crew(answer, prompts=None):
    """Thay crewai.Crew: trả về `answer` (hoặc raise nếu là Exception)."""
    class FakeCrew:
        def __init__(self, tasks, **_):
            if prompts is not None:
                prompts.append(tasks[0].description)

        def kickoff(self):
            if isinstance(answer, Exception):
                raise answer
            return answer
    return FakeCrew


def analysis_json(**overrides):
    data = {
        "paper_type": "research",
        "metadata": {"title": "Wrong", "authors": ["P. Lewis"], "year": 2020, "venue": "NeurIPS"},
        "research_problem": {"problem_statement": "Dense retrieval is slow on large corpora.", "motivation": "Latency matters."},
        "methodology": {"core_method": "Token graph", "key_components": ["graph"], "technical_details": "Builds a graph."},
        "experimental_setup": {"datasets": [], "baselines": [], "evaluation_metrics": []},
        "key_findings": {"main_results": "Twice as fast.", "conclusions": "Graphs help."},
        "critical_analysis": {"strengths": ["fast"], "limitations": ["small"], "potential_applications": ["search"]},
        "relevance_score": 3, "novelty_score": 6,
        "one_sentence_summary": "A token graph for retrieval.", "citation_key": "lewis2020rag",
    }
    data.update(overrides)
    return json.dumps(data)


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.agents = []

    def search(self, answer, get, found=None):
        class SearchCrew(fake_crew(answer)):
            def __init__(crew, agents, **kwargs):
                super().__init__(**kwargs)
                crew.agent, = agents
                self.agents.append(crew.agent)

            def kickoff(crew):
                crew.agent.tools_results.append({"result": found or answer})
                return super().kickoff()
        with patch.object(nodes, "Crew", SearchCrew), patch.object(httpx, "get", get), \
                patch.object(search_tool, "_search", side_effect=search_tool.DDGSException("no network in test")):
            return nodes.search_node({"topic": "rag"})

    def arxiv_down(self, _url, **_):
        raise httpx.ConnectTimeout("timed out")

    def arxiv_pages(self, **pages):
        """Giả lập arxiv.org: id_<số> -> (mã HTTP, HTML); ID lạ trả 404."""
        def get(url, **_):
            status, text = pages.get("id_" + url.rsplit("/", 1)[1].replace(".", "_"), (404, "Not found"))
            return httpx.Response(status, text=text, request=httpx.Request("GET", url))
        return get

    PAGE = (200, '<meta name="citation_title" content="RAG &amp; Security" /><meta name="citation_author" content="Zhang, Susan" />'
                 '<meta name="citation_author" content="Küttler, Vincent" /><meta name="citation_author" content="OpenAI" />'
                 '<meta name="citation_date" content="2025/09/01" /><meta name="citation_online_date" content="2026/01/02" />')
    PAGE_METADATA = {"title": "RAG & Security", "authors": ["Susan Zhang", "Vincent Küttler", "OpenAI"], "year": 2025, "venue": "arXiv"}

    def test_only_papers_the_search_tool_returned(self):
        found = str([{"url": "https://arxiv.org/html/2507.18910v1"}, {"url": "https://arxiv.org/abs/2407.13193"},
                     {"url": "https://arxiv.org/pdf/2005.11401"}, {"url": "https://arxiv.org/abs/2312.10997"}])
        out = self.search("arxiv.org/pdf/2308.05672v1.pdf arxiv.org/abs/2407.13193", self.arxiv_down, found)
        # Bỏ ID model bịa (2308.05672), giữ lựa chọn của model lên đầu, bù cho đủ 3 bằng kết quả tìm kiếm
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2407.13193", "2507.18910", "2005.11401"])

    def test_each_run_has_its_own_search_agent(self):
        self.search("arxiv.org/abs/2407.13193", self.arxiv_down)
        out = self.search("arxiv.org/abs/2005.11401", self.arxiv_down)
        self.assertIsNot(*self.agents)
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2005.11401"])

    def test_id_at_end_of_sentence_is_not_a_second_paper(self):
        papers = nodes.extract_arxiv_papers("https://arxiv.org/abs/2005.11401. https://arxiv.org/pdf/2005.11401v4")
        self.assertEqual([p["url"] for p in papers], ["https://arxiv.org/pdf/2005.11401.pdf"])

    def test_topic_is_searched_directly_when_the_agent_finds_too_little(self):
        with patch.object(nodes, "ddg_scholar_search", SimpleNamespace(run=lambda query: [{"url": f"arxiv.org/abs/2407.1319{len(query)}"}])):
            out = self.search("arxiv.org/abs/2308.05672", self.arxiv_down, found="[{'error': 'No results found.'}]")
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2407.13193"])

    def test_scholar_search_retries_until_it_gets_arxiv_links(self):
        replies = [search_tool.DDGSException("No results found."), [{"url": "https://example.com"}], [{"url": "https://arxiv.org/abs/2407.13193"}]]
        with patch.object(search_tool, "_search", side_effect=replies) as search:
            found = search_tool.ddg_scholar_search.run(query="rag", max_results=3)
        self.assertEqual(found, replies[2])
        self.assertEqual([c.args for c in search.call_args_list], [("rag site:arxiv.org", 10)] * 3)

    def test_arxiv_call_has_a_timeout(self):
        with patch.object(httpx, "get", side_effect=httpx.ConnectTimeout("stop")) as get:
            self.assertEqual(nodes.fetch_arxiv_metadata(["2407.13193"]), {"2407.13193": None})
        self.assertLessEqual(get.call_args.kwargs["timeout"], 15)

    def test_metadata_comes_from_arxiv_and_unknown_ids_are_dropped(self):
        out = self.search("arxiv.org/abs/2509.20324 arxiv.org/abs/9912.99999", self.arxiv_pages(id_2509_20324=self.PAGE))
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2509.20324"])
        self.assertEqual(out["search_results"][0]["metadata"], self.PAGE_METADATA)

    def test_journal_reference_is_the_venue(self):
        page = (200, self.PAGE[1] + '<td class="tablecell label">Report&nbsp;number:</td>\n<td class="tablecell jref">CERN-PH-EP-2012-218</td>'
                                    '<td class="tablecell label">Journal&nbsp;reference:</td>\n<td class="tablecell jref">Phys.Lett. B716 (2012) 1-29</td>')
        out = self.search("arxiv.org/abs/2509.20324", self.arxiv_pages(id_2509_20324=page))
        self.assertEqual(out["search_results"][0]["metadata"]["venue"], "Phys.Lett. B716 (2012) 1-29")

    def test_one_broken_arxiv_page_does_not_cost_the_others_their_metadata(self):
        out = self.search("arxiv.org/abs/2407.13193 arxiv.org/abs/2509.20324",
                          self.arxiv_pages(id_2407_13193=(503, "busy"), id_2509_20324=self.PAGE))
        self.assertEqual([(p["arxiv_id"], p.get("metadata")) for p in out["search_results"]],
                         [("2407.13193", None), ("2509.20324", self.PAGE_METADATA)])

    def test_arxiv_down_keeps_the_papers(self):
        out = self.search("arxiv.org/abs/2509.20324", self.arxiv_down)
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2509.20324"])

    def test_arxiv_page_without_metadata_keeps_the_papers(self):
        out = self.search("arxiv.org/abs/2509.20324", self.arxiv_pages(id_2509_20324=(200, "<html>Are you a robot?</html>")))
        self.assertEqual([p["arxiv_id"] for p in out["search_results"]], ["2509.20324"])

    def test_crewai_never_asks_a_question_in_the_terminal(self):
        # input() bị treo của CrewAI làm bước import Marker sau đó treo theo (Windows)
        with patch.object(crewai_tracing, "is_first_execution", return_value=True), \
                patch.object(crewai_tracing, "has_user_declined_tracing", return_value=False), \
                patch("builtins.input", side_effect=AssertionError("asked")):
            self.assertFalse(crewai_tracing.should_auto_collect_first_time_traces())
            self.assertFalse(crewai_tracing.prompt_user_for_trace_viewing(timeout_seconds=1))


class DownloadTest(unittest.TestCase):
    def test_interrupted_download_is_retried_next_time(self):
        def body(ok):
            yield b"%PDF-1.7 "
            self.assertEqual(list(Path(tmp).glob("*.pdf")), [])  # bị tắt ngang ở đây cũng không để lại .pdf dở
            if not ok:
                raise httpx.ReadTimeout("cut")
            yield b"rest"
        attempts = iter([False, True])
        transport = httpx.MockTransport(lambda _req: httpx.Response(200, content=body(next(attempts))))
        real_client = httpx.Client
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(pdf_tool, "PAPERS_DIR", Path(tmp)), \
                patch.object(pdf_tool.httpx, "Client", lambda **kw: real_client(transport=transport, **kw)):
            first = pdf_tool.download_pdf_tool.run(url="https://arxiv.org/pdf/1.pdf")
            self.assertIn("Error", first)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            second = pdf_tool.download_pdf_tool.run(url="https://arxiv.org/pdf/1.pdf")
            self.assertEqual(Path(second).read_bytes(), b"%PDF-1.7 rest")


class ParseTest(unittest.TestCase):
    def test_marker_is_loaded_once_and_freed_before_ollama_runs(self):
        events = []

        class Converter:
            def __init__(self, config, artifact_dict):
                pass

            def __call__(self, path):
                events.append(Path(path).stem)
                return path
        with tempfile.TemporaryDirectory() as tmp, patch.object(pdf_tool, "MARKDOWN_DIR", Path(tmp)), \
                patch("marker.models.create_model_dict", lambda: events.append("load") or {}), \
                patch("marker.converters.pdf.PdfConverter", Converter), \
                patch("marker.output.text_from_rendered", lambda r: ("some words " * 200, "", {})), \
                patch("torch.cuda.empty_cache", lambda: events.append("free")), \
                patch.object(nodes, "release_ollama_vram", lambda: events.append("ollama out")):
            pdfs = {n: Path(tmp) / f"{n}.pdf" for n in ("a", "b")}
            for pdf in pdfs.values():
                pdf.write_bytes(b"%PDF")
            state = {"search_results": [{"url": n} for n in pdfs]}
            with patch.object(nodes, "download_pdf_tool", SimpleNamespace(run=lambda url: str(pdfs[url]))):
                self.assertEqual(len(nodes.parse_node(state)["markdown_paths"]), 2)
                self.assertEqual(events, ["ollama out", "load", "a", "b", "free"])
                # Đã có markdown: không đuổi Ollama khỏi GPU, không nạp Marker
                self.assertEqual(len(nodes.parse_node(state)["markdown_paths"]), 2)
                self.assertEqual(events, ["ollama out", "load", "a", "b", "free"])


    def test_scanned_pdf_is_parsed_again_with_ocr(self):
        class Converter:
            def __init__(self, config, artifact_dict):
                self.text = "{0}------\n\n" if config.get("disable_ocr") else "scanned words " * 200

            def __call__(self, _path):
                return self.text
        with tempfile.TemporaryDirectory() as tmp, patch.object(pdf_tool, "MARKDOWN_DIR", Path(tmp)), \
                patch("marker.models.create_model_dict", dict), patch("marker.converters.pdf.PdfConverter", Converter), \
                patch("marker.output.text_from_rendered", lambda text: (text, "", {})):
            (Path(tmp) / "scan.pdf").write_bytes(b"%PDF")
            md_path = pdf_tool.parse_pdf_tool.run(pdf_path=str(Path(tmp) / "scan.pdf"))
            self.assertIn("scanned words", Path(md_path).read_text(encoding="utf-8"))
        pdf_tool.release_marker_vram()


class SectionTest(unittest.TestCase):
    def test_numbered_and_bold_headings_are_standard_sections(self):
        body = "Some sentence with content here. " * 20
        cases = {
            "Introduction": "introduction", "1 Introduction": "introduction", "1. Introduction": "introduction",
            "**1 Introduction**": "introduction", "I. INTRODUCTION": "introduction", "**IV. Results**": "results",
            "Conclusion": "conclusion", "Limitations": "discussion", "3.2. Experimental Setup": "experiments",
        }
        for heading, expected in cases.items():
            with self.subTest(heading):
                out = reader.process_paper_sections({heading: body, "Other": body}, {}, "research", body)
                self.assertIn(expected, out["sections"])

    def read(self, markdown):
        with tempfile.TemporaryDirectory() as tmp:
            md = Path(tmp) / "2401.00001_ab.md"
            md.write_text(markdown, encoding="utf-8")
            return reader.read_paper_sections.run(markdown_path=str(md))["sections"]

    BODY = "Some sentence with content here. " * 10

    def test_abstract_below_the_title_is_kept_without_the_authors(self):
        for abstract in ("*Abstract*—We rank graphs. ", "Abstract\n\nWe rank graphs. ", "## Abstract\n\nWe rank graphs. "):
            with self.subTest(abstract):
                out = self.read(f"# Token Graphs\n\nSusan Zhang, MIT\n\n{abstract}{self.BODY}\n\n# 1 Introduction\n\n{self.BODY}")
                self.assertTrue(out["abstract"].startswith("We rank graphs."), out)
                self.assertNotIn("Susan Zhang", str(out))

    def test_sections_with_the_same_heading_are_all_kept(self):
        out = self.read(f"# Token Graphs\n\nSusan Zhang\n\n# Intro\n\n{self.BODY}\n\n# Results\n\nFirst. {self.BODY}\n\n# Results\n\nSecond. {self.BODY}")
        self.assertIn("First.", out["results"])
        self.assertIn("Second.", out["results"])

    def test_reference_list_is_not_sent_to_the_llm(self):
        out = self.read(f"# Token Graphs\n\nSusan Zhang\n\n# Intro\n\n{self.BODY}\n\n# Results\n\n{self.BODY}\n\n# References\n\n[1] Lewis. {self.BODY}")
        self.assertEqual(sorted(out), ["introduction", "results"])


class AnalyzeTest(unittest.TestCase):
    META = {"title": "Token Graphs", "authors": ["Susan Zhang", "Vincent Küttler"], "year": 2026, "venue": "arXiv"}

    def analyze(self, answer, text="Token Graphs. We evaluate on HotPotQA with BM25 and research data.", metadata=META, prompts=None, names=None, asked=None):
        """names: câu trả lời của lượt hỏi riêng về dataset, baseline và metric."""
        def ask(_llm, prompt):
            if asked is not None:
                asked.append(prompt)
            if isinstance(names, Exception):
                raise names
            return json.dumps(names or {})
        with tempfile.TemporaryDirectory() as tmp:
            md = Path(tmp) / "2606.30093_ab.md"
            md.write_text(text + "\n\n" + "Filler sentence without any name. " * 10, encoding="utf-8")
            saved = []
            with patch.object(nodes, "Crew", fake_crew(answer, prompts)), patch.object(nodes.time, "sleep"), \
                    patch.object(nodes, "release_ollama_vram"), patch.object(nodes, "save_paper_to_db", saved.append), \
                    patch.object(type(get_llm()), "call", ask):
                out = nodes.analyze_node({
                    "topic": "quantum chemistry", "markdown_paths": [str(md)],
                    "search_results": [{"arxiv_id": "2606.30093", "metadata": metadata}],
                })
        self.assertEqual(out["analyses"], saved)
        return out

    def test_arxiv_metadata_replaces_llm_metadata(self):
        a = self.analyze(analysis_json())["analyses"][0]
        self.assertEqual(a["metadata"], self.META)
        self.assertEqual(a["citation_key"], "zhang2026")
        self.assertEqual(a["arxiv_id"], "2606.30093")

    def test_without_arxiv_metadata_llm_authors_are_not_trusted(self):
        text = "# Token Graphs for Fast Retrieval\n\nShi Qiuc, Hong Kong\n\n## Abstract\nText."
        a = self.analyze(analysis_json(), text=text, metadata=None)["analyses"][0]
        self.assertEqual(a["metadata"], {"title": "Token Graphs for Fast Retrieval", "authors": ["Unknown Author"], "year": 2026, "venue": "arXiv"})

    def test_topic_comes_after_the_paper_text(self):
        # Vòng lặp tool của CrewAI chèn "ignore all previous instructions" sau khi đọc paper,
        # khi đó survey về RAG vẫn được 9/10 cho chủ đề san hô.
        prompts = []
        self.analyze(analysis_json(), prompts=prompts)
        self.assertLess(prompts[0].index("We evaluate on HotPotQA with BM25"), prompts[0].index("quantum chemistry"))
        self.assertEqual(create_analyzer_agent().tools, [])

    def test_names_missing_from_the_paper_are_dropped(self):
        setup = {"datasets": ["WikiSQL", "HotpotQA (distractor)"], "baselines": ["DPR", "BM25"], "evaluation_metrics": ["Exact Match (EM)"]}
        a = self.analyze(analysis_json(), names=setup)["analyses"][0]
        self.assertEqual(a["experimental_setup"], {"datasets": ["HotpotQA (distractor)"], "baselines": ["BM25"], "evaluation_metrics": []})

    def test_dataset_of_related_work_only_is_dropped(self):
        paper = ("# T\n\n# 1. Introduction\nWe use GSM8K.\n\n## <span id=\"p\"></span>**2. Related Works**\nOthers train on JFT.\n\n## 2.1. More\nAnd on C4.\n\n"
                 "# 3. Results\nWe beat BM25 on HotpotQA.\n\n# References\n[1] X.")
        setup = {"datasets": ["GSM8K", "JFT", "C4", "HotpotQA"], "baselines": ["BM25"], "evaluation_metrics": []}
        a = self.analyze(analysis_json(), text=paper, names=setup)["analyses"][0]
        self.assertEqual(a["experimental_setup"], {**setup, "datasets": ["GSM8K", "HotpotQA"]})

    def test_name_matching(self):
        paper = nodes._normalize_name("Table 1: Recall, R@5 and Exact Match on dataset 1 of HotPotQA and open research data. MS MARCO.")
        for name, expected in {
            "HotpotQA": True, "MS-MARCO dataset": True, "Exact Match (EM)": True, "Recall@10": True, "R@5": True, "HotpotQA dataset": True,
            "dataset 1": False, "baseline 1": False, "P@1": False, "TriviaQA (open)": False, "ARC": False, "Baseline": False,
        }.items():
            with self.subTest(name):
                self.assertEqual(nodes._is_mentioned(name, paper), expected)

    def test_answer_with_latex_backslashes_is_read(self):
        for raw, expected in ((r'{"a": "\(\mathcal{K}\)"}', r"\(\mathcal{K}\)"), (r'{"a": "\\alpha \% \"x\"\n"}', '\\alpha \\% "x"\n')):
            with self.subTest(raw):
                self.assertEqual(nodes._extract_json_from_text(raw), {"a": expected})
        self.assertFalse(nodes._is_mentioned(r"\(\mathcal{K}\)", nodes._normalize_name(r"Let \(\mathcal{K}\) be a dataset.")))

    def test_names_given_as_one_string_are_split(self):
        setup = {"datasets": "HotpotQA, WikiSQL, HotpotQA", "baselines": "BM25 baseline", "evaluation_metrics": []}
        a = self.analyze(analysis_json(), names=setup)["analyses"][0]
        self.assertEqual(a["experimental_setup"], {"datasets": ["HotpotQA"], "baselines": ["BM25 baseline"], "evaluation_metrics": []})

    def test_a_sentence_given_instead_of_a_list_stays_whole(self):
        critical = {"strengths": ["fast"], "limitations": "Small, English-only data.", "potential_applications": None}
        a = self.analyze(analysis_json(critical_analysis=critical))["analyses"][0]
        self.assertEqual(a["critical_analysis"], {"strengths": ["fast"], "limitations": ["Small, English-only data."], "potential_applications": ["N/A"]})

    def test_long_answers_fit_the_schema(self):
        a = self.analyze(analysis_json(methodology={"core_method": "x" * 300}, one_sentence_summary="word " * 100))["analyses"][0]
        self.assertLessEqual(len(a["methodology"]["core_method"]), 200)
        self.assertLessEqual(len(a["one_sentence_summary"]), 300)

    def test_survey_names_are_not_added_or_removed_by_guesswork(self):
        text = "Cora, Citeseer and PubMed. High-precision data for ARC."
        setup = {"datasets": ["Cora", "Citeseer", "PubMed"], "baselines": [], "evaluation_metrics": []}
        a = self.analyze(analysis_json(paper_type="survey"), text=text, names=setup)["analyses"][0]
        self.assertEqual(a["experimental_setup"], setup)

    def test_names_are_read_from_parts_the_analysis_does_not_see(self):
        # Paper bị cắt còn 36000 ký tự, bảng kết quả ở cuối thường bị mất
        filler = "\n\n".join(f"# Part {i}\n\n" + "Plain words about graphs. " * 400 for i in range(12))
        paper = f"# Title\n\n{filler}\n\n# Appendix\n\nThe benchmark datasets are HotpotQA and SQuAD.\n\n# References\n\n[1] Kim. The TriviaQA benchmark dataset."
        prompts, asked = [], []
        a = self.analyze(analysis_json(), text=paper, prompts=prompts, asked=asked, names={"datasets": ["SQuAD"]})["analyses"][0]
        self.assertNotIn("SQuAD", prompts[0])
        self.assertIn("The benchmark datasets are HotpotQA and SQuAD.", asked[0])
        self.assertNotIn("TriviaQA", asked[0])
        self.assertLess(len(asked[0]), 14000)
        self.assertEqual(a["experimental_setup"]["datasets"], ["SQuAD"])

    def test_result_tables_are_copied_from_the_paper(self):
        def table(name, start, rows=5):
            return f"| Method | DSC | HD |\n|---|---|---|\n" + "\n".join(f"| {name}{i} [\\[8\\]](#page-1) | **{start + i}.21** | {i}.02 |  " + f"{i}.55 |" for i in range(rows))
        paper = "\n\n".join(["# Title", "Table 1: Data sizes", "| Set | Size |\n|---|---|\n| A | 1.5 |", "<span id=\"p\"></span>Table 2: Results on Synapse", table("Net", 80),
                              table("Second", 60), table("Third", 40), "Text."])
        a = self.analyze(analysis_json(), text=paper)["analyses"][0]
        self.assertTrue(a["result_tables"].startswith("Table 2: Results on Synapse\n|Method|DSC|HD|\n|Net0 [8]|80.21|0.02|0.55|\n"), a["result_tables"])
        self.assertIn("Second4", a["result_tables"])
        self.assertNotIn("Third", a["result_tables"])
        self.assertNotIn("Set", a["result_tables"])
        self.assertIn("|Net0 [8]|80.21|0.02|0.55|", nodes.format_analyses_for_llm([a]))
        # Marker dồn nhiều hàng vào một ô bằng <br>: tách lại thành hàng, không để số dính liền
        joined = table("Net", 80) + "\n| A<br>B | 1.5<br>2.5 | **3.5**<br>4.5 | 5.5<br>6.5 |\n| C<br>D | 7.5 | 8.5<br>9.5 | 0.5 |"
        copied = nodes._result_tables(joined)
        self.assertIn("|A|1.5|3.5|5.5|\n|B|2.5|4.5|6.5|\n|C D|7.5|8.5 9.5|0.5|", copied)
        # Có paper đặt chú thích dưới bảng: không gắn chú thích của bảng trước cho bảng sau
        below = "\n\n".join([table("Net", 80), "Table 1: On Synapse", table("Second", 60), "Table 2: On ACDC"])
        self.assertEqual([line for line in nodes._result_tables(below).split("\n") if "Table" in line], ["Table 1: On Synapse", "Table 2: On ACDC"])
        # Bảng trong bài khảo sát là kết quả của người khác; bảng quá dài làm Groq từ chối prompt
        self.assertEqual(self.analyze(analysis_json(paper_type="survey"), text=paper)["analyses"][0]["result_tables"], "")
        self.assertEqual(self.analyze(analysis_json(), text=table("Net", 10, rows=200))["analyses"][0]["result_tables"], "")

    def test_best_values_of_a_table_are_worked_out_by_code(self):
        # Bảng thật hay bị dồn nhiều số vào một ô, nên chỉ dựa vào thứ tự các số trong hàng
        merged = ["|Methods||DSC HD|", "|UNet [1]||76.85 39.70 ± 1.25|", "|Swin2.5 [12] 79.13 21.55|||", "|Ours||82.21 27.02|"]
        self.assertEqual(nodes._column_ranges(merged),
                         "Lowest and highest per column: value 1: 76.85 (UNet) to 82.21 (Ours); value 2: 21.55 (Swin2.5) to 39.70 (UNet)")
        named = ["|Method|DSC|HD|", "|A|1.5|3.5|", "|B|2.5|2.5|", "|C|0.5|9.5|"]
        self.assertIn("HD: 2.5 (B) to 9.5 (C)", nodes._column_ranges(named))
        speed = ["|Models|EN-DE|", "|Base|1.0x|", "|SpecDec(k=25)|5.1X|", "|Ours|4.7×|"]
        self.assertIn("EN-DE: 1.0 (Base) to 5.1 (SpecDec(k=25))", nodes._column_ranges(speed))
        # Bảng xoay ngang: mỗi hàng là một chỉ số, so theo cột là vô nghĩa
        self.assertEqual(nodes._column_ranges(["|p0|0.60|0.70|", "|GFLOPs|70.2|73.4|", "|mIoU|46.8|48.0|"]), "")
        # Phương pháp nằm ở cột: so các phương pháp trong từng hàng, hai đầu mỗi bên để biết cả hạng nhì
        columns = ["||DATASET|METRIC|HA|GWNET|PDF|STAE|STG|", "|PEMS03|AVERAGE|MAE|32.62|14.59|14.94|15.35|14.47|", "|||MAPE|30.60%|15.52%|15.82%|15.18%|14.41%|"]
        self.assertEqual(nodes._column_ranges([*columns, "|||RMSE|9.5|8.5|7.5|6.5|5.5|"]),
                         "Each row from lowest to highest: PEMS03 AVERAGE MAE: 14.47 (STG), 14.59 (GWNET) ... 15.35 (STAE), 32.62 (HA); "
                         "MAPE: 14.41 (STG), 15.18 (STAE) ... 15.82 (PDF), 30.60 (HA); RMSE: 5.5 (STG), 6.5 (STAE) ... 8.5 (GWNET), 9.5 (HA)")
        plain = ["||A|B|", "|MAE|1.5|2.5|", "|RMSE|4.5|3.5|", "|Top-1 Acc (%)|80.5|81.5|"]
        self.assertIn("RMSE: 3.5 (B), 4.5 (A); Top-1 Acc (%): 80.5 (A), 81.5 (B)", nodes._column_ranges(plain))
        # "Dataset" mà chỉ có một cột nhãn: hàng có thể là phương pháp, cột là bộ test; không đoán
        self.assertEqual(nodes._column_ranges(["|Dataset|STS12|STS13|", "|GenSE|72.09|85.24|", "|DINO|70.27|81.26|", "|SynCSE|76.11|84.49|"]), "")
        # Tên cột không khớp với số thì không đoán
        self.assertEqual(nodes._column_ranges(["|Dataset||B|", *plain[1:]]), "")
        # Hàng thiếu số thì không biết số nào thuộc cột nào: không đoán
        self.assertEqual(nodes._column_ranges([*named, "|D|1.5|-|"]), "")
        self.assertEqual(nodes._column_ranges([*named, "||1.5|2.5|"]), "")

    def test_a_gap_the_paper_does_cover_is_not_a_limitation(self):
        paper = ("# Title\n\n# Adaptive Attacks\nWe test adaptive attacks. We leave sampling-based decoding as future work.\n\n"
                 "# References\nSampling-based decoding. Sampling-based decoding.")
        limits = ["Does not fully address adaptive attacks", "Does not explore sampling-based decoding", "Lacks human evaluation", "Small adaptive attacks set"]
        critical = {"strengths": ["fast"], "limitations": limits, "potential_applications": ["chat"]}
        a = self.analyze(analysis_json(critical_analysis=critical), text=paper)["analyses"][0]
        self.assertEqual(a["critical_analysis"]["limitations"], limits[1:])

    def test_paper_is_kept_when_the_names_cannot_be_read(self):
        asked = []
        a = self.analyze(analysis_json(), names=RuntimeError("timed out"), asked=asked)["analyses"][0]
        self.assertEqual(len(asked), 2)  # Ollama rồi Groq
        self.assertEqual(a["experimental_setup"], {"datasets": [], "baselines": [], "evaluation_metrics": []})

    def test_review_in_the_title_does_not_make_a_survey(self):
        a = self.analyze(analysis_json(), metadata={**self.META, "title": "Automated Peer Review Generation"})["analyses"][0]
        self.assertEqual(a["paper_type"], "research")

    def test_backup_llm_gets_a_shorter_paper(self):
        # Groq miễn phí chỉ nhận 7000 token mỗi phút
        prompts = []
        paper = "\n\n".join(f"# {name}\n\n" + "Some words. " * 1500 for name in ("Title", "Introduction", "Background", "Methods", "Results"))
        self.analyze(RuntimeError("timed out"), text=paper, prompts=prompts)
        self.assertGreater(len(prompts[0]), 25000)
        self.assertLess(len(prompts[1]), 23000)

    def test_score_written_as_a_fraction(self):
        a = self.analyze(analysis_json(relevance_score="8/10", novelty_score="high"))["analyses"][0]
        self.assertEqual((a["relevance_score"], a["novelty_score"]), (8, None))

    def test_missing_fields_are_marked_na(self):
        answer = analysis_json(research_problem={"problem_statement": "Slow."}, critical_analysis=None, relevance_score=None, one_sentence_summary=None)
        a = self.analyze(answer)["analyses"][0]
        self.assertEqual(a["research_problem"], {"problem_statement": "Slow.", "motivation": "N/A"})
        self.assertEqual(a["critical_analysis"]["limitations"], ["N/A"])
        self.assertEqual(a["one_sentence_summary"], "N/A")
        self.assertIsNone(a["relevance_score"])

    def test_answer_without_content_is_a_failure(self):
        self.assertEqual(self.analyze('{"paper_type": "research"}')["status"], "analyze_failed")


class KnowledgeBaseTest(unittest.TestCase):
    def test_same_citation_key_different_papers_are_both_saved(self):
        class Embed(EmbeddingFunction):
            def __init__(self): pass
            def __call__(self, input): return [[1.0, float(len(t))] for t in input]
        collection = chromadb.EphemeralClient().get_or_create_collection("test", embedding_function=Embed())
        with patch.object(kb, "get_chroma_collection", lambda: collection):
            for arxiv_id, author in (("2401.00001", "A"), ("2401.00002", "Unknown Author"), ("2401.00002", "B")):
                kb.save_paper_to_db({"arxiv_id": arxiv_id, "citation_key": "wang2024", "metadata": {"title": arxiv_id, "authors": [author]}})
        # Lưu lại cùng paper thì cập nhật, không giữ "Unknown Author" của lần arXiv lỗi
        self.assertEqual(sorted((m["title"], m["authors"]) for m in collection.get()["metadatas"]), [("2401.00001", "A"), ("2401.00002", "B")])

    def test_papers_with_the_name_in_the_question_come_first(self):
        texts = {"A": "Which papers use data? A general study of all retrieval.", "D": "An LLM with ALL-IN-ONE design, RAG and MS-MARCO.",
                 "C": "RAG for LLMs on Natural Questions.", "B": "RAG on HotPotQA. Uses all data."}
        found = {"ids": [list(texts)], "documents": [list(texts.values())], "metadatas": [[{"title": t} for t in texts]],
                 "distances": [[0.1, 0.2, 0.3, 0.4]]}
        collection = SimpleNamespace(count=lambda: 4, query=lambda n_results, **_: {k: [v[0][:n_results]] for k, v in found.items()})
        with patch.object(kb, "get_chroma_collection", return_value=collection):
            for question, expected in {
                "Which papers use HotpotQA?": "BAD", "which papers use hotpotqa": "BAD", "Which papers use Natural Questions?": "CAD",
                "Which papers use MS MARCO?": "DAC", "Which RAG papers use HotpotQA?": "BDC", "limitations of LLMs": "DCA",
                "Which papers use all data?": "ADC", "Which papers use TriviaQA?": "ADC",
            }.items():
                with self.subTest(question):
                    self.assertEqual("".join(p["metadata"]["title"] for p in kb.search_knowledge_base(question, top_k=3)), expected)

    def test_rag_reads_the_result_tables_of_the_first_papers(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, patch.object(kb, "CHROMA_PERSIST_DIR", Path(tmp) / "db"), \
                patch("ollama.Client.embed", return_value={"embeddings": [[1.0, 2.0]]}) as embed, patch("litellm.completion", return_value=iter([])) as completion:
            for i in range(4):
                kb.save_paper_to_db({"arxiv_id": f"2401.0000{i}", "metadata": {"title": f"P{i}"}, "result_tables": f"|PKD|38.{i}|\n|Ours|39.{i}|"})
            embedded = str(embed.call_args_list)
            kb.rag_query("which is best?", top_k=4)
        prompt = str(completion.call_args.kwargs["messages"][0]["content"])
        self.assertEqual(prompt.count("|PKD|38."), 3)  # 10 paper kèm bảng thì prompt dài quá num_ctx
        self.assertRegex(prompt, r"\|PKD\|38\.\d\|\n\|Ours\|")
        self.assertNotIn("PKD", embedded)  # bảng số không được làm lệch vector tìm kiếm

    def test_answer_sources_can_be_found_in_the_library(self):
        chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Both help [1, 2]."))])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, patch.object(kb, "CHROMA_PERSIST_DIR", Path(tmp) / "db"), \
                patch("ollama.Client.embed", return_value={"embeddings": [[1.0, 2.0]]}), patch("litellm.completion", return_value=iter([chunk])):
            for i in range(3):
                kb.save_paper_to_db({"arxiv_id": f"2401.0000{i}", "metadata": {"title": f"P{i}"}})
            sources = kb.rag_query("which is best?", top_k=3)["sources"]
            titles = dict(zip(*[kb.get_chroma_collection().get()[key] for key in ("ids", "metadatas")]))
        self.assertEqual([s["number"] for s in sources], [1, 2])  # [1, 2] cũng là trích dẫn
        self.assertEqual([titles[s["id"]]["title"] for s in sources], [s["title"] for s in sources])

    def test_deleted_knowledge_base_is_empty_and_usable(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, patch.object(kb, "CHROMA_PERSIST_DIR", Path(tmp) / "db"), \
                patch("ollama.Client.embed", return_value={"embeddings": [[1.0, 2.0]]}):
            paper = {"arxiv_id": "2401.00001", "metadata": {"title": "A"}}
            kb.save_paper_to_db(paper)
            self.assertTrue(kb.reset_knowledge_base()[0])
            self.assertEqual(kb.get_chroma_collection().count(), 0)
            kb.save_paper_to_db(paper)
            self.assertEqual(kb.get_chroma_collection().count(), 1)

    def test_embeddings_stay_off_the_gpu(self):
        with patch("ollama.Client.embed", return_value={"embeddings": [[1.0, 2.0]]}) as embed, \
                patch.object(kb.chromadb, "PersistentClient") as client:
            kb.get_chroma_collection()
            embed_text = client.return_value.get_or_create_collection.call_args.kwargs["embedding_function"]
            self.assertEqual([list(v) for v in embed_text(["graph"])], [[1.0, 2.0]])
        self.assertEqual(embed.call_args.kwargs["options"], {"num_gpu": 0})
        self.assertEqual(embed_text.name(), "ollama")  # đổi tên là Chroma từ chối mở database cũ

    def test_rag_answer_is_shown_while_it_is_written(self):
        papers = [{"metadata": {"title": t}, "full_snippet": t, "similarity": 8.0} for t in ("A", "B")]
        chunks = [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=c))]) for c in ("Graphs", " help [2].", None)]
        shown = []
        with patch.object(kb, "search_knowledge_base", return_value=papers), \
                patch("litellm.completion", return_value=iter(chunks)) as completion:
            result = kb.rag_query("why graphs?", on_text=shown.append)
        self.assertEqual(shown, ["Graphs", "Graphs help [2]."])
        self.assertEqual((result["answer"], [s["title"] for s in result["sources"]]), ("Graphs help [2].", ["B"]))
        self.assertTrue(completion.call_args.kwargs["stream"])
        # num_ctx khác model chính thì Ollama phải nạp lại model
        self.assertEqual(completion.call_args.kwargs["num_ctx"], get_llm("primary").additional_params["num_ctx"])


class CritiqueTest(unittest.TestCase):
    def critique(self, answer, retry_count=0):
        state = {"analyses": [], "literature_review": "draft", "retry_count": retry_count}
        with patch.object(type(get_llm()), "call", side_effect=[answer] * 4), patch.object(nodes.time, "sleep"):
            out = nodes.critique_node(state)
        return out["critique_result"], workflow.check_critique_status({**state, **out})

    def test_unusable_critic_is_unverified_not_approved(self):
        for answer in ("The review invents results.", '{"score": 2, "feedback": "bad"}', RuntimeError("ollama down")):
            with self.subTest(answer):
                result, route = self.critique(answer)
                self.assertIsNone(result["is_valid"])
                self.assertNotEqual(result["score"], 10)
                self.assertEqual(route, "end")

    def test_rejection_is_revised_until_rounds_run_out(self):
        bad = '{"is_valid": false, "score": 3, "feedback": "wrong"}'
        self.assertEqual([self.critique(bad, n)[1] for n in range(nodes.MAX_REVISIONS + 1)], ["revise", "revise", "end"])

    def test_approval_ends(self):
        result, route = self.critique('{"is_valid": true, "score": 9, "feedback": "No issues found"}')
        self.assertTrue(result["is_valid"])
        self.assertEqual(route, "end")

    def test_critic_is_asked_again_when_its_answer_is_cut_off(self):
        busy = RuntimeError("Rate limit reached. Please try again in 50s.")
        cut = '{"is_valid": false, "score": 6, "feedback": "1. The review says 38.7. Wait, let me check'
        with patch.object(type(get_llm()), "call", side_effect=[busy, cut, busy, '{"is_valid": true, "score": 9}']) as call, patch.object(nodes.time, "sleep"):
            out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
        self.assertEqual((out["critique_result"]["is_valid"], call.call_count), (True, 4))

    def test_wrong_gains_are_sent_back_even_when_the_critic_approves(self):
        analyses = [{"metadata": {"title": "CrossKD"}, "key_findings": {"main_results": "DSC improves by 1.14% to 83.36."}}]
        right = ("It gains +1.14 % on Synapse (83.36 vs. 82.21). AP rises from 31.9 to 34.8 (+2.9). From 50.0 to 55.0 is +10.0 %.\n"
                 "| 38.7 | +5.5 | 35.8 |\nRM + PFI reaches 34.8 AP.")
        wrong = "The best setup reaches **38.7** AP (↑\u202f+3.9 over the baseline **35.8** AP) on COCO."
        for answer, note in (('{"is_valid": true, "score": 9, "feedback": "No issues found"}', ""), ('{"is_valid": false, "score": 5, "feedback": "Bad [2]."}', "Bad [2].")):
            with self.subTest(answer), patch.object(type(get_llm()), "call", return_value=answer):
                run = lambda review: nodes.critique_node({"analyses": analyses, "literature_review": review})["critique_result"]
                self.assertNotIn("+", run(right)["feedback"])
                result = run(f"{right} {wrong}")
                self.assertIs(result["is_valid"], False)
                self.assertTrue(result["feedback"].startswith(note))
                self.assertIn("+3.9", result["feedback"])
                self.assertNotIn("No issues found", result["feedback"])

    def test_critic_reads_the_same_source_as_the_writer(self):
        analyses = [{"metadata": {"title": "Token Graphs"}, "critical_analysis": {"limitations": ["Needs tuning"]}, "result_tables": "|Net|80.21|",
                     "methodology": {"technical_details": "Up-weights hard negatives."}}]
        with patch.object(type(get_llm()), "call", return_value="{}") as call:
            nodes.critique_node({"analyses": analyses, "literature_review": "draft"})
        prompt = call.call_args.args[0]
        self.assertIn(nodes.format_analyses_for_llm(analyses), prompt)
        self.assertIn("not stated by the authors): Needs tuning", prompt)
        self.assertIn("Up-weights hard negatives.", prompt)

    def test_critic_is_not_sent_the_generated_reference_list(self):
        # Danh sách do code tạo từ metadata; gửi kèm từng làm prompt vượt 7000 token của Groq đúng 15 token
        analyses = [{"arxiv_id": "2606.30093", "metadata": {"title": "Token Graphs", "authors": ["Susan Zhang"], "year": 2026}}]
        review = nodes._with_references("Token graphs help [1].", analyses)
        self.assertIn("arXiv:2606.30093", review)
        with patch.object(type(get_llm()), "call", return_value='{"is_valid": true, "score": 9}') as call:
            nodes.critique_node({"analyses": analyses, "literature_review": review})
        prompt = call.call_args.args[0]
        self.assertIn("Token graphs help [1].", prompt)
        self.assertNotIn("## References", prompt)
        self.assertNotIn("arXiv:2606.30093", prompt)

    def test_critic_checks_before_it_decides_and_errors_stay_in_the_terminal(self):
        with patch.object(type(get_llm()), "call", side_effect=RuntimeError("rejected in organization org_123")) as call:
            out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
        self.assertNotIn("org_123", out["critique_result"]["feedback"])
        self.assertIn("terminal", out["critique_result"]["feedback"])
        prompt = call.call_args.args[0]
        self.assertLess(prompt.index('"checks"'), prompt.index('"is_valid"'))

    def test_local_model_only_comments_when_the_daily_quota_is_used_up(self):
        spent = RuntimeError("Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 37m31.584s.")
        for verdict in ("true", "false"):
            answer = f'{{"is_valid": {verdict}, "score": 8, "feedback": "Check [2]."}}'
            with self.subTest(verdict), patch.object(type(get_llm()), "call", side_effect=[spent, answer]) as call, patch.object(nodes.time, "sleep") as sleep:
                out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
            # Model local hay chê nhầm: không được duyệt bài, cũng không được bắt sửa bài
            self.assertEqual((out["critique_result"]["is_valid"], out["critique_result"]["score"], out["status"]), (None, None, "completed"))
            self.assertIn("Check [2].", out["critique_result"]["feedback"])
            self.assertIn("hint only", out["critique_result"]["feedback"])
            self.assertEqual((call.call_count, sleep.call_count), (2, 0))

    def test_critic_waits_as_long_as_groq_asks(self):
        busy = RuntimeError("RateLimitError: Rate limit reached. Please try again in 12.24s. Need more tokens?")
        with patch.object(type(get_llm()), "call", side_effect=[busy, '{"is_valid": true, "score": 9}']), patch.object(nodes.time, "sleep") as sleep:
            out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
        self.assertTrue(out["critique_result"]["is_valid"])
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [13.24])

    def test_waiting_for_groq_does_not_use_up_the_critic_attempts(self):
        busy = lambda wait: RuntimeError(f"RateLimitError: Rate limit reached on tokens per minute (TPM). Please try again in {wait}. Need more tokens?")
        # Đúng chuỗi của một lượt chạy thật từng kết thúc "chưa kiểm chứng" khi chỉ còn phải chờ 0,2 giây
        answers = [busy("7.868571428s"), '{"checks": "1. The review', busy("53.46s"), busy("202.5ms"), '{"is_valid": true, "score": 9}']
        with patch.object(type(get_llm()), "call", side_effect=answers), patch.object(nodes.time, "sleep"):
            out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
        self.assertIs(out["critique_result"]["is_valid"], True)

    def test_critic_gives_up_when_groq_stays_busy(self):
        busy = RuntimeError("RateLimitError: Rate limit reached. Please try again in 50s.")
        with patch.object(type(get_llm()), "call", side_effect=busy) as call, patch.object(nodes.time, "sleep") as sleep:
            out = nodes.critique_node({"analyses": [], "literature_review": "draft"})
        self.assertIsNone(out["critique_result"]["is_valid"])
        self.assertEqual((call.call_count, sleep.call_count), (7, 5))  # 6 lần hỏi Groq, 1 lần hỏi model local


class ReviewTest(unittest.TestCase):
    ANALYSES = [
        {"arxiv_id": "2606.30093", "metadata": {"title": "Token Graphs", "authors": ["Susan Zhang", "A B", "C D", "E F"], "year": 2026}},
        {"arxiv_id": "2407.13193", "metadata": {"title": "RAG Survey", "authors": ["Wei Li"], "year": 2024}},
    ]
    REFS = "## References\n\n[1] Susan Zhang, A B, C D, et al. Token Graphs. 2026. arXiv:2606.30093.\n\n[2] Wei Li. RAG Survey. 2024. arXiv:2407.13193.\n"

    def run_nodes(self, *answers):
        """synthesize rồi revise, trả về state và các file báo cáo."""
        state = {"topic": "Đồ thị: RAG?", "analyses": self.ANALYSES, "critique_result": {"feedback": "fix"}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(nodes, "REPORTS_DIR", Path(tmp)), patch.object(nodes.time, "sleep"):
            for node, answer in zip((nodes.synthesize_node, nodes.revise_node), answers):
                with patch.object(nodes, "Crew", fake_crew(answer)):
                    state.update(node(state))
            return state, {f.name: f.read_text(encoding="utf-8") for f in Path(tmp).iterdir()}

    def test_references_are_written_from_the_metadata(self):
        for tail in ("## References\n[1] P. Lewis. Wrong. 2020.\n- [2]", "**References**\n1. P. Lewis", ""):
            with self.subTest(tail):
                state, _ = self.run_nodes(f"# Review\nAs [1] shows.\n\n{tail}", f"# Revised\nAs [2] shows.\n\n{tail}")
                self.assertEqual(state["literature_review"], f"# Revised\nAs [2] shows.\n\n{self.REFS}")

    def test_claims_the_source_cannot_back_are_reworded(self):
        draft = ("GLoG gives statistically significant Dice improvements, yet the authors note a possible limitation: tuning. "
                 "Both [2] and [3] acknowledge that tuning matters. The authors of [1] also caution that data is scarce. "
                 "The authors propose a filter and note its cost.")
        fixed = ("GLoG gives significant Dice improvements, yet the analysis suggests a possible limitation: tuning. "
                 "The analysis suggests that tuning matters. The analysis suggests that data is scarce. "
                 "The authors propose a filter and note its cost.")
        state, _ = self.run_nodes(draft, draft)
        self.assertEqual(state["literature_review"], f"{fixed}\n\n{self.REFS}")
        tested = [{**self.ANALYSES[0], "key_findings": {"main_results": "A gain that is statistically significant (p < 0.05)."}}]
        self.assertIn("statistically significant Dice", nodes._with_references(draft, tested))

    def test_revision_updates_the_report_of_the_same_run(self):
        state, files = self.run_nodes("# Draft", "# Revised")
        self.assertEqual(list(files.values()), [state["literature_review"]])
        self.assertIn("# Revised", state["literature_review"])

    def test_each_run_keeps_its_own_report(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nodes, "REPORTS_DIR", Path(tmp)), \
                patch.object(nodes, "Crew", fake_crew("# Review")):
            paths = []
            for topic in ("a", "a", "Đồ thị: RAG?"):
                paths.append(nodes.synthesize_node({"topic": topic, "analyses": self.ANALYSES})["report_path"])
                time.sleep(0.05)  # đồng hồ Windows có bước tới 16 ms
            self.assertEqual(len(set(paths)), 3)
            self.assertTrue(all(Path(p).exists() for p in paths))

    def test_failed_revision_keeps_the_draft(self):
        state, files = self.run_nodes("# Draft", RuntimeError("groq down"))
        self.assertEqual(state["status"], "revision_failed")
        self.assertIn("# Draft", state["literature_review"])
        self.assertEqual(list(files.values()), [state["literature_review"]])

    def test_revision_that_was_cut_off_keeps_the_draft(self):
        draft = "# Review\n\n## Introduction\nText [1].\n\n## Research Gaps\n- Gap.\n\n## Conclusion\nThe end."
        for cut in ("# Review\n\n## Introduction\nText [1].\n\n## Research Gaps\n- **A possible limitation of [3",
                    "# Review\n\n## Introduction\nText [1].\n\n## Research Gaps\n- Gap.\n\n## Conclusion\nThe"):
            with self.subTest(cut[-20:]):
                state, files = self.run_nodes(draft, cut)
                self.assertEqual(state["status"], "revision_failed")
                self.assertEqual(state["literature_review"], f"{draft}\n\n{self.REFS}")
                self.assertEqual(list(files.values()), [state["literature_review"]])
        complete = draft.replace("Conclusion", "Conclusion & Future Directions").replace("The end.", "**A new end.**")
        state, _ = self.run_nodes(draft, complete)
        self.assertEqual(state["status"], "revised")

    def test_revision_leaves_room_for_the_whole_review(self):
        # Groq dừng ở 3072 token, tính cả phần suy luận ẩn
        self.assertEqual(get_llm("revision").reasoning_effort, "low")

    def test_revision_too_large_for_groq_is_sent_without_tables(self):
        prompts = []
        class Crew(fake_crew("# Revised", prompts)):
            def kickoff(self):
                if "|Net|80.21|" in prompts[-1]:
                    raise RuntimeError("Request too large for model: Limit 8000, Requested 8074")
                return super().kickoff()
        analyses = [{**self.ANALYSES[0], "result_tables": "|Net|80.21|"}, self.ANALYSES[1]]
        with tempfile.TemporaryDirectory() as tmp, patch.object(nodes, "Crew", Crew), patch.object(nodes.time, "sleep"):
            out = nodes.revise_node({"topic": "t", "analyses": analyses, "literature_review": "# Draft", "critique_result": {"feedback": "fix"},
                                     "report_path": str(Path(tmp) / "r.md")})
        self.assertEqual(out["status"], "revised")
        self.assertIn("# Revised", out["literature_review"])
        self.assertEqual(analyses[0]["result_tables"], "|Net|80.21|")

    def test_small_model_never_rewrites_the_review_of_the_large_one(self):
        for key, tiers in (("key", ["revision"] * 2), ("", ["primary"] * 2)):
            with self.subTest(key), patch.dict(nodes.os.environ, GROQ_API_KEY=key), patch("src.utils.llm_config.get_llm", side_effect=get_llm) as chosen:
                state, _ = self.run_nodes("# Draft", RuntimeError("Rate limit reached"))
                self.assertEqual([call.args[0] for call in chosen.call_args_list if call.args][-2:], tiers)
                self.assertIn("# Draft", state["literature_review"])

    def test_failed_synthesis_is_reported(self):
        state, files = self.run_nodes(RuntimeError("groq down"))
        self.assertEqual(state["status"], "fallback")
        self.assertIn("groq down", state["error_message"])
        self.assertIn("Token Graphs", state["literature_review"])
        self.assertEqual(len(files), 1)


class SettingsTest(unittest.TestCase):
    def test_ollama_address_and_model_come_from_the_env(self):
        code = ("import httpx, src.utils.knowledge_base as kb, src.graph.nodes as n; calls = [];"
                "httpx.post = lambda url, json, **k: calls.append((url, json['model'])); n.time.sleep = lambda s: None;"
                "kb.CpuOllamaEmbedding = lambda url, **k: calls.append(url);"
                "kb.chromadb.PersistentClient = lambda **k: SimpleNamespace(get_or_create_collection=lambda **k: None);"
                "n.release_ollama_vram(); kb.get_chroma_collection(); sys.stderr.write(repr(calls))")
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run(
                [sys.executable, "-W", "ignore", "-c", "import sys, dotenv; from types import SimpleNamespace; dotenv.load_dotenv = lambda **k: None;" + code],
                cwd=tmp, capture_output=True, text=True, encoding="utf-8",
                env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "OLLAMA_BASE_URL": "http://gpu-box:9999", "OLLAMA_MODEL": "tiny"})
        self.assertIn("[('http://gpu-box:9999/api/generate', 'tiny'), 'http://gpu-box:9999/api/embeddings']", out.stderr)


class AppTestCase(unittest.TestCase):
    def run_app(self, *tail, chunks=None):
        chunks = chunks or [{"synthesize": {"literature_review": "MY REVIEW", "status": "completed"}}, *tail]
        graph = SimpleNamespace(stream=lambda *_a, **_k: iter(chunks))
        with patch.object(workflow, "research_graph", graph), \
                patch.object(kb, "get_chroma_collection", side_effect=RuntimeError("no db in test")):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.chat_input[0].set_value("rag").run()
        self.assertFalse(app.exception)
        text = "\n".join(m.value for m in app.markdown)
        return app, text, "\n".join(w.value for w in app.main.warning)

    def critique(self, is_valid, score, feedback):
        return {"critique": {"critique_result": {"is_valid": is_valid, "score": score, "feedback": feedback}, "status": "completed"}}

    def test_failed_revision_still_shows_the_review(self):
        app, text, warning = self.run_app(
            self.critique(False, 4, "fix [2]"),
            {"revise": {"literature_review": "MY REVIEW", "status": "revision_failed", "error_message": "groq down"}})
        self.assertIn("MY REVIEW", text)
        self.assertIn("fix [2]", warning)
        self.assertNotIn("groq down", warning)  # lỗi gốc có mã tổ chức Groq
        self.assertEqual(app.session_state.messages[-1]["literature_review"], "MY REVIEW")

    def test_rejected_review_shows_the_feedback(self):
        _, text, warning = self.run_app(self.critique(False, 3, "claim X is invented"))
        self.assertIn("MY REVIEW", text)
        self.assertIn("claim X is invented", warning)

    def test_unverified_review_is_flagged(self):
        _, text, warning = self.run_app(self.critique(None, None, "ollama down"))
        self.assertIn("MY REVIEW", text)
        self.assertIn("chưa được kiểm chứng", warning)

    def test_status_line_names_the_step_that_is_running(self):
        steps = [("search", {}), ("parse", {}), ("analyze", {}), ("synthesize", {"literature_review": "MY REVIEW"}),
                 ("critique", {"critique_result": {"is_valid": False, "score": 4}, "status": "needs_revision"}),
                 ("revise", {"status": "completed"}), ("critique", {"critique_result": {"is_valid": True, "score": 9}, "status": "completed"})]
        shown, seen = [], []
        real_markdown = DeltaGenerator.markdown

        def markdown(dg, body, *args, **kwargs):
            shown.extend(line for line in str(body).splitlines() if "**Đang" in line)
            return real_markdown(dg, body, *args, **kwargs)

        def stream():
            for node, data in steps:
                seen.append(shown[-1] if shown else "")  # dòng trạng thái trong lúc node này chạy
                yield {node: data}
        with patch.object(DeltaGenerator, "markdown", markdown):
            self.run_app(chunks=stream())
        for line, words in zip(seen, ["tìm kiếm", "parse PDF", "phân tích", "viết Literature", "phản biện", "sửa Literature", "phản biện"], strict=True):
            self.assertIn(words, line)

    def test_scores_and_errors_stay_after_the_next_click(self):
        scored = {"analyze": {"analyses": [{"metadata": {"title": "P1"}, "relevance_score": 9, "novelty_score": 7}]}}
        failed = {"search": {"status": "search_failed", "error_message": "No arXiv URLs found"}}
        def visible(app):
            return "\n".join([*(t.value.to_string() for t in app.table), *(e.value for e in app.main.error)])
        for chunks, expected in (([scored, {"synthesize": {"literature_review": "MY REVIEW"}}], "9/10"), ([failed], "No arXiv URLs found")):
            with self.subTest(expected), patch.object(kb, "get_chroma_collection", side_effect=RuntimeError("no db in test")):
                app, _, _ = self.run_app(chunks=chunks)
                self.assertIn(expected, visible(app))
                app.run()
                self.assertIn(expected, visible(app))

    def test_controls_that_would_kill_a_run_are_locked_while_it_runs(self):
        def stream():
            st.stop()  # dừng trang ở đúng lúc pipeline đang chạy để xem trạng thái các nút
            yield
        with patch.object(kb, "get_chroma_collection", side_effect=RuntimeError("no db in test")):
            app, _, _ = self.run_app(chunks=stream())
            # nút xóa kho nằm ở trang khác, menu bị khóa thì không tới được
            self.assertTrue(app.sidebar.radio[0].disabled and app.chat_input[0].disabled)
            self.assertFalse(app.get("popover"))
            app.run()
        self.assertFalse(app.sidebar.radio[0].disabled)

    def test_paper_count_is_updated_after_a_run(self):
        saved = []

        def stream(*_a, **_k):
            saved.extend([{"year": 2020}, {"year": 2024}])
            yield {"synthesize": {"literature_review": "MY REVIEW", "status": "completed"}}
        collection = SimpleNamespace(count=lambda: len(saved), get=lambda **_k: {"metadatas": saved})
        with patch.object(workflow, "research_graph", SimpleNamespace(stream=stream)), \
                patch.object(kb, "get_chroma_collection", return_value=collection):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            self.assertEqual([m.value for m in app.sidebar.metric], ["0"])
            app.chat_input[0].set_value("rag").run()
        self.assertFalse(app.exception)
        self.assertEqual([m.value for m in app.sidebar.metric], ["2", "2020 - 2024"])

    def test_rag_page_shows_the_answer_as_it_grows(self):
        shown = []
        real_markdown = DeltaGenerator.markdown

        def markdown(dg, body, *args, **kwargs):
            shown.append(body)
            return real_markdown(dg, body, *args, **kwargs)

        def rag_query(query, top_k, on_text):
            on_text("Graphs")
            return {"answer": "Graphs help.", "confidence": 8.0,
                    "sources": [{"number": 1, "title": "P1", "year": 2024, "authors": "A", "similarity": 8.0}]}
        with patch.object(kb, "get_chroma_collection", side_effect=RuntimeError("no db in test")), \
                patch.object(kb, "rag_query", rag_query), patch.object(DeltaGenerator, "markdown", markdown):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.sidebar.radio[0].set_value("Hỏi đáp").run()
            app.chat_input[0].set_value("why graphs?").run()
        self.assertFalse(app.exception)
        self.assertIn("Graphs", shown)
        text = [m.value for m in app.main.markdown]
        self.assertIn("Graphs help.", text)
        self.assertNotIn("Graphs", text)  # bản viết dở được thay, không nằm lại trên trang
        self.assertIn("P1", "\n".join(text))
        self.assertIn("8.0/10", app.main.caption[0].value)  # độ tương đồng không mất khi vẽ lại trang

    def test_paper_list_can_be_filtered(self):
        metadatas = [{"title": "Graph RAG", "year": 2024, "authors": "An"}, {"title": "Dense Retrieval", "year": 2020, "authors": "Binh"}]
        documents = ["Title:\nGraph RAG\n\nOne Sentence Summary:\nUses graphs.\n\nCore Method:\nGraph index", "old format"]
        collection = SimpleNamespace(count=lambda: 2, get=lambda **_k: {"metadatas": metadatas, "documents": documents})
        with patch.object(kb, "get_chroma_collection", return_value=collection):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.sidebar.radio[0].set_value("Kho paper").run()
            text = "\n".join(m.value for m in app.main.markdown)
            self.assertIn("**Core Method**", text)
            self.assertNotIn("Title:", text)
            self.assertIn("old format", text)
            for keyword, titles in (("binh", ["Dense Retrieval"]), ("2024", ["Graph RAG"]), ("zzz", [])):
                app.main.text_input[0].set_value(keyword).run()
                self.assertEqual([e.label.split(" :gray")[0] for e in app.main.expander], titles)
        self.assertFalse(app.exception)

    def test_deleting_the_knowledge_base_needs_confirmation(self):
        with patch.object(kb, "get_chroma_collection", side_effect=RuntimeError("no db in test")), \
                patch.object(kb, "reset_knowledge_base", return_value=(False, "test")) as reset:
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.sidebar.radio[0].set_value("Kho paper").run()
            popover, = app.main.get("popover")
            button, = popover.button
            self.assertIn("Không khôi phục được", popover.warning[0].value)
            reset.assert_not_called()
            button.click().run()
            reset.assert_called_once()
        self.assertFalse(app.exception)

    def test_approved_review_has_no_warning(self):
        _, text, warning = self.run_app(self.critique(True, 9, "No issues found"))
        self.assertIn("MY REVIEW", text)
        self.assertEqual(warning, "")


if __name__ == "__main__":
    unittest.main()
