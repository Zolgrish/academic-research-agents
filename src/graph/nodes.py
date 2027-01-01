from pathlib import Path
import re
import os
import json
from typing import List
from rich import print
from crewai import Task, Crew
from langgraph.config import get_config, get_stream_writer
import html
import httpx
import time
import unicodedata
from datetime import datetime
from itertools import permutations

from src.graph.state import ResearchState
from src.agents.search_agent import create_search_agent
from src.tools.duckduckgo_tool import ddg_scholar_search
from src.tools.pdf_parser_tool import download_pdf_tool, markdown_path_for, parse_pdf_tool, release_marker_vram
from src.models.paper_analysis import PaperAnalysis
from src.tools.paper_reader_tool import _normalize_heading, extract_metadata, extract_sections, read_paper_sections
from src.agents.synthesizer_agent import create_synthesizer_agent
from src.utils.knowledge_base import save_paper_to_db
from src.utils.llm_config import OLLAMA_BASE, OLLAMA_MODEL

MAX_REVISIONS = 2


class Stopped(Exception):
    """Người dùng đã bấm dừng."""


def _paper_done(arxiv_id: str, ok: bool) -> None:
    """Báo ra stream là một paper đã xong, và dừng ở đây nếu người dùng muốn dừng."""
    try:
        config = get_config()
    except RuntimeError:  # node được gọi trực tiếp, không qua graph
        return
    get_stream_writer()({"arxiv_id": arxiv_id, "ok": ok})
    # Chỉ thoát vòng lặp stream() thì LangGraph vẫn chạy hết node này
    stop = config["configurable"].get("stop")
    if stop and stop.is_set():
        raise Stopped


def release_ollama_vram():
    """Giải phóng VRAM của Ollama"""
    try:
        httpx.post(f"{OLLAMA_BASE}/api/generate", json={
            "model": OLLAMA_MODEL,
            "keep_alive": 0,
            "prompt": ""
        }, timeout=10)
        print("[yellow]🧹 Đã giải phóng VRAM của Ollama[/]")
        time.sleep(2)
    except Exception as e:
        print(f"[red]⚠️ Không thể giải phóng VRAM: {e}[/]")

def _extract_json_from_text(text: str):
    """Cố gắng lấy dict JSON từ raw text của LLM."""
    if not text:
        return None

    text = text.strip()

    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None

    json_str = m.group(0)

    try:
        return json.loads(json_str)
    except Exception:
        pass

    fixed = json_str
    fixed = fixed.replace("```json", "").replace("```", "")
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)
    # Công thức chép từ paper như \(\mathcal{K}\) có dấu \ đơn, sai cú pháp JSON
    fixed = re.sub(r'\\(["\\/bfnrtu])|\\', lambda m: m.group(0) if m.group(1) else r"\\", fixed)

    try:
        return json.loads(fixed)
    except Exception:
        return None


def _smart_truncate(text: str, max_len: int) -> str:
    """Cắt chuỗi thông minh tại ranh giới câu/chữ để giữ nguyên ý nghĩa."""
    if not isinstance(text, str):
        text = str(text or 'N/A')
    if len(text) <= max_len:
        return text

    cut_chars = ['. ', '? ', '! ', '.\n', '?\n', '!\n']
    best_cut = 0
    for char in cut_chars:
        pos = text.rfind(char, 0, max_len)
        if pos > best_cut:
            best_cut = pos + 1

    if best_cut > max_len * 0.5:
        return text[:best_cut].strip()

    for char in [', ', '; ', ',\n']:
        pos = text.rfind(char, 0, max_len)
        if pos > max_len * 0.5:
            return text[:pos].strip() + "..."

    space_pos = text.rfind(' ', 0, max_len)
    if space_pos > max_len * 0.5:
        return text[:space_pos].strip() + "..."

    return text[:max_len].strip() + "..."


def _sanitize_analysis(parsed_json: dict, metadata: dict) -> dict:
    """Ép output của LLM về đúng schema.

    Metadata lấy từ arXiv, không lấy của LLM. Phần LLM không trả lời được ghi "N/A",
    không chèn nội dung thay thế.
    """
    parsed_json['metadata'] = metadata

    last_name = unicodedata.normalize('NFKD', metadata['authors'][0].split()[-1])
    last_name = re.sub(r'[^a-zA-Z]', '', last_name).lower() or 'paper'
    parsed_json['citation_key'] = f"{last_name}{metadata['year']}"

    if parsed_json.get('paper_type') not in ['research', 'survey']:
        title_lower = metadata['title'].lower()
        parsed_json['paper_type'] = 'survey' if any(
            k in title_lower for k in ['survey', 'review', 'overview', 'taxonomy']
        ) else 'research'

    for section in ['research_problem', 'methodology', 'experimental_setup', 'key_findings', 'critical_analysis']:
        if not isinstance(parsed_json.get(section), dict):
            parsed_json[section] = {}

    def clean_text(val, max_len):
        val = str(val or '').strip()
        return _smart_truncate(val, max_len - 3) if val else 'N/A'  # chừa chỗ cho "..."

    def clean_list(val):
        if not isinstance(val, list):
            val = [val]
        return [str(i).strip() for i in val if i]

    max_lengths = {
        ('research_problem', 'problem_statement'): 800,
        ('research_problem', 'motivation'): 500,
        ('methodology', 'core_method'): 200,
        ('methodology', 'technical_details'): 1000,
        ('key_findings', 'main_results'): 1000,
        ('key_findings', 'conclusions'): 1000,
    }
    for (section, field), max_len in max_lengths.items():
        parsed_json[section][field] = clean_text(parsed_json[section].get(field), max_len)
    parsed_json['one_sentence_summary'] = clean_text(parsed_json.get('one_sentence_summary'), 300)

    methodology = parsed_json['methodology']
    methodology['key_components'] = clean_list(methodology.get('key_components'))[:15] or ['N/A']
    critical = parsed_json['critical_analysis']
    for field in ['strengths', 'limitations', 'potential_applications']:
        critical[field] = clean_list(critical.get(field))[:8] or ['N/A']
    experiment = parsed_json['experimental_setup']
    for field in ['datasets', 'baselines', 'evaluation_metrics']:
        names = experiment.get(field)
        experiment[field] = list(dict.fromkeys(clean_list(names.split(',') if isinstance(names, str) else names)))

    for score_field in ['relevance_score', 'novelty_score']:
        try:
            score = int(float(str(parsed_json.get(score_field)).split("/")[0]))  # "8/10" -> 8
        except (TypeError, ValueError):
            score = None
        parsed_json[score_field] = score if score and 1 <= score <= 10 else None

    return parsed_json


def _normalize_name(text: str) -> str:
    """'MS-MARCO dataset' và 'MS MARCO' cùng thành ' ms marco ' để so khớp nguyên từ."""
    text = re.sub(r'(?<=\w\w)@\s*\w+', ' ', text.lower())  # Recall@K -> Recall, giữ nguyên P@1
    text = re.sub(r'[^a-z0-9]+', ' ', text)
    text = re.sub(r'\b(?:datasets?|benchmarks?|corpus|scores?|baselines?|metrics?)\b', ' ', text)
    return f" {' '.join(text.split())} "


def _is_mentioned(name: str, normalized_text: str) -> bool:
    """Tên (hoặc phần viết tắt trong ngoặc) có thật sự xuất hiện trong paper không."""
    # shortcut: không phân biệt hoa thường, "MATH" vẫn khớp chữ "math"; sửa khi gặp tên sai kiểu này
    variants = [re.sub(r'\([^)]*\)', ' ', name), *re.findall(r'\((\w*[A-Z]\w*[A-Z]\w*)\)', name)]
    if "\\" in name:  # công thức LaTeX, không phải tên
        return False
    # Phải có chữ cái: "dataset 1" chép từ prompt chỉ còn "1", paper nào cũng có
    return any(re.search('[a-z]', v) and v in normalized_text for v in map(_normalize_name, variants))


def extract_arxiv_papers(text: str) -> List[dict]:
    """Quét text output của Agent để tìm các ID arXiv và chuẩn hóa thành URL PDF"""
    ids = re.findall(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})", text)
    papers = []
    seen = set()
    for arxiv_id in ids:
        if arxiv_id not in seen:
            seen.add(arxiv_id)
            papers.append({
                "title": f"ArXiv Paper {arxiv_id}",
                "url": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                "arxiv_id": arxiv_id
            })
    return papers


def fetch_arxiv_metadata(arxiv_ids: List[str]) -> dict:
    """Metadata thật từ trang arxiv.org/abs. ID không tồn tại thì vắng mặt, trang lỗi thì là None.

    Không dùng API export.arxiv.org: nó hay treo hàng chục giây.
    """
    metadata = {}
    for arxiv_id in arxiv_ids:
        try:
            page = httpx.get(f"https://arxiv.org/abs/{arxiv_id}", timeout=15, follow_redirects=True)
            if page.status_code == 404:
                continue
            page.raise_for_status()
            tags = {"title": [], "author": [], "date": []}
            for name, value in re.findall(r'<meta name="citation_(title|author|date)" content="([^"]*)"', page.text):
                tags[name].append(" ".join(html.unescape(value).split()))
            venue = re.search(r'Journal&nbsp;reference:</td>\s*<td class="tablecell jref">([^<]+)', page.text)
            names = [author.partition(", ") for author in tags["author"][:5]]  # "Zhang, Susan"
            metadata[arxiv_id] = {
                "title": tags["title"][0],
                "authors": [f"{first} {last}".strip() for last, _, first in names],
                "year": int(tags["date"][0][:4]),
                "venue": html.unescape(venue[1]).strip() if venue else "arXiv",
            }
        except Exception as e:
            print(f"[yellow]⚠️ Không đọc được trang arXiv của {arxiv_id}, sẽ đọc metadata từ PDF: {e!r}[/]")
            metadata[arxiv_id] = None
    return metadata


# ==========================================
# LANGGRAPH NODES
# ==========================================
def search_node(state: ResearchState) -> dict:
    """Node 1: Tìm kiếm papers và extract URLs thông minh"""
    print(f"\n[bold cyan]🔍 [Search Node] Đang tìm papers về: {state['topic']}[/]\n")

    search_agent = create_search_agent()  # mỗi lượt một agent, để hai lượt cùng lúc không lẫn kết quả
    task = Task(
        description=f"""Find 3 recent and important academic papers about: '{state['topic']}'.
        You MUST include the direct arXiv URLs (format: https://arxiv.org/pdf/xxxx.xxxxx or https://arxiv.org/abs/xxxx.xxxxx) for each paper.
        Never repeat a query. Only list papers that appear in the tool results.
        Return the result as a numbered list.""",
        expected_output="A numbered list of 3 papers with their titles and arXiv URLs.",
        agent=search_agent,
    )
    crew = Crew(agents=[search_agent], tasks=[task], verbose=False)
    result = crew.kickoff()

    # Model hay bịa ID có thật nhưng của bài khác lĩnh vực: chỉ nhận ID mà tool đã trả về
    found = extract_arxiv_papers(str([r["result"] for r in search_agent.tools_results]))
    if len(found) < 3:
        found = extract_arxiv_papers(str([found, ddg_scholar_search.run(query=state['topic'])]))
    chosen = [p for p in extract_arxiv_papers(str(result)) if p in found]
    papers = (chosen + [p for p in found if p not in chosen])[:3]

    known = fetch_arxiv_metadata([p['arxiv_id'] for p in papers])
    papers = [p for p in papers if p['arxiv_id'] in known]
    for p in papers:
        if metadata := known[p['arxiv_id']]:
            p.update(title=metadata["title"], metadata=metadata)

    if not papers:
        print("[red]❌ [Search Node] Không tìm thấy URL arXiv nào trong output.[/]")
        return {"search_results": [], "status": "search_failed", "error_message": "No arXiv URLs found"}

    print(f"[green]✅ [Search Node] Tìm thấy {len(papers)} papers hợp lệ.[/]")
    for p in papers:
        print(f"   - {p['arxiv_id']}: {p['url']}")

    return {"search_results": papers, "status": "searched"}


def parse_node(state: ResearchState) -> dict:
    """Node 2: Tải và Parse PDF (Có quản lý VRAM & Chịu lỗi)"""
    print(f"\n[bold cyan]📄 [Parse Node] Đang tải và parse {len(state['search_results'])} papers...[/]\n")

    pdf_paths = {}  # đường dẫn PDF: arxiv_id
    for paper in state['search_results']:
        pdf_path = str(download_pdf_tool.run(url=paper['url']))
        if os.path.exists(pdf_path):
            pdf_paths[pdf_path] = paper.get('arxiv_id')
        else:
            print(f"  [red]❌ Lỗi download: {pdf_path}[/]")
            _paper_done(paper.get('arxiv_id'), False)

    if any(not markdown_path_for(p).exists() for p in pdf_paths):
        release_ollama_vram()

    parsed_paths = []
    for pdf_path, arxiv_id in pdf_paths.items():
        print(f"  📄 Đang xử lý: {os.path.basename(pdf_path)}")
        ok = False
        try:
            md_path = parse_pdf_tool.run(pdf_path=pdf_path)
            if "Error" in str(md_path) or not os.path.exists(str(md_path)):
                print(f"  [red]❌ Lỗi parse: {md_path}[/]")
            else:
                parsed_paths.append(str(md_path))
                ok = True
                print(f"  [green]✅ Đã lưu Markdown: {os.path.basename(md_path)}[/]")
        except Exception as e:
            print(f"  [red]❌ Exception khi xử lý {pdf_path}: {e}[/]")
        _paper_done(arxiv_id, ok)
    release_marker_vram()

    if not parsed_paths:
        return {"markdown_paths": [], "status": "parse_failed", "error_message": "No papers parsed successfully"}

    return {"markdown_paths": parsed_paths, "status": "parsed"}


# === JSON SCHEMA cho Analyzer (thay thế output_pydantic) ===
_ANALYZER_SCHEMA_HINT = """
Example of the expected JSON format (DO NOT copy these placeholder words into output):
{
  "paper_type": "research",
  "research_problem": {
    "problem_statement": "Extract the real problem statement from the paper text here...",
    "motivation": "Extract motivation here..."
  },
  "methodology": {
    "core_method": "string",
    "key_components": ["component 1", "component 2"],
    "technical_details": "string"
  },
  "key_findings": {
    "main_results": "string",
    "conclusions": "string"
  },
  "critical_analysis": {
    "strengths": ["strength 1"],
    "limitations": ["limitation 1"],
    "potential_applications": ["application 1"]
  },
  "relevance_score": 5,
  "novelty_score": 5,
  "one_sentence_summary": "string"
}
"""

def _evaluation_passages(markdown: str, max_chars: int = 12000) -> str:
    """Các đoạn nói nhiều nhất về dataset và cách đánh giá, lấy từ toàn bộ paper."""
    chunks = []
    for heading, text in (extract_sections(markdown) or {"": markdown}).items():
        if _normalize_heading(heading).lower() in ("references", "bibliography"):
            continue
        chunk = ""
        for line in text.split("\n"):  # cắt theo dòng để không làm đứt tên
            chunk += line + "\n"
            if len(chunk) > 1000:
                chunks.append(chunk)
                chunk = ""
        chunks.append(chunk)

    words = r"\b(?:datasets?|benchmarks?|corpus|corpora|metrics?|baselines?|evaluat\w+)\b"
    picked, total = [], 0
    for i in sorted(range(len(chunks)), key=lambda i: -len(re.findall(words, chunks[i], re.IGNORECASE))):
        if total + len(chunks[i]) <= max_chars:
            picked.append(i)
            total += len(chunks[i])
    return "\n...\n".join(chunks[i] for i in sorted(picked))


def _extract_names(markdown: str) -> dict:
    """Hỏi riêng tên dataset, baseline, metric.

    Hỏi chung với phần phân tích thì model hay trả danh sách trống, và paper dài bị cắt mất bảng kết quả.
    """
    from src.utils.llm_config import get_llm

    prompt = f"""These are passages from one academic paper.

=== PASSAGES START ===
{_evaluation_passages(markdown)}
=== PASSAGES END ===

List the names the passages mention:
- datasets: datasets, benchmarks and corpora used for training or evaluation, or discussed if the paper is a survey. Not models, not methods.
- baselines: other methods or systems the paper compares with.
- evaluation_metrics: every measure the results are reported in, including quality scores, rates, speed and cost.
Copy every name exactly as written. Never add a name that is not in the passages. Use [] only if the passages name none.
Output only JSON: {{"datasets": [], "baselines": [], "evaluation_metrics": []}}"""

    for tier in ("primary", "backup"):
        try:
            names = _extract_json_from_text(get_llm(tier).call(prompt))
            if isinstance(names, dict):
                return names
            print(f"  [yellow]⚠️ LLM {tier} trả danh sách dataset/metric không đọc được[/]")
        except Exception as e:
            print(f"  [yellow]⚠️ LLM {tier} không đọc được dataset/metric: {str(e)[:120]}[/]")
    return {}


def _uncovered(limitations: List[str], markdown: str) -> List[str]:
    """Bỏ câu chê paper thiếu một thứ mà thân bài nhắc từ 2 lần: model chỉ đọc bản rút gọn nên hay chê oan."""
    body = re.split(r"(?im)^#+.*\breferences\W*$", markdown)[0].lower()
    kept = []
    for limitation in limitations:
        missing = re.search(r"\b(?:not|no|lacks?(?: of)?) (?:(?:fully|explicitly) )?(?:(?:address|explore|consider|evaluate|cover|discuss|include|provide|assess) )?(\S+ .+?)\W*$",
                            limitation.lower())
        if not missing or body.count(missing.group(1)) < 2:
            kept.append(limitation)
    return kept


def _column_ranges(rows: List[str]) -> str:
    """Xếp hạng sẵn các phương pháp theo từng cột (hoặc từng hàng): cả người viết lẫn critic đều đọc nhầm thứ hạng trong bảng số."""
    number = r"(?<![\w.])\d+\.\d+(?!\w)"
    parsed = []
    for row in rows:
        text = re.sub(r"±\s*[\d.]+|\[[\d, ]+\]|(?<=\d)[xX×](?!\w)", "", row.replace("|", " "))
        if values := re.findall(number, text):
            parsed.append((" ".join(re.split(number, text)[0].split()), values))
    width = len(parsed[0][1]) if parsed else 0
    # Có số ngay ở hàng tiêu đề là bảng xoay ngang: mỗi hàng là một chỉ số khác nhau
    if len(parsed) < 3 or re.search(number, rows[0]) or any(len(values) != width or not label for label, values in parsed):
        return ""
    # shortcut: chỉ nhận ra vài chỉ số hay gặp; bảng có hàng là chỉ số khác sẽ bị so nhầm theo cột, khi đó thêm tên vào đây
    metric = r"(?i)\b(MAE|RMSE|MSE|MAPE|acc|accuracy|F1|AUC|AUROC|precision|recall|BLEU|m?IoU|DSC|HD|AP|mAP|G?FLOPs|PSNR|SSIM|FID)\b"
    first = re.match(r"\|*\s*(dataset|metric|task)s?\s*\|", rows[0], re.IGNORECASE)
    if first or all(re.search(metric, label) for label, _ in parsed):
        # Chỉ một cột nhãn "Dataset" thì hàng có thể lại là phương pháp: không chắc thì không xếp hạng
        if first and first.group(1).lower() != "metric" and len(rows[0].strip("|").split("|")) - width < 2:
            return ""
        methods = [" ".join(re.sub(r"\[[\d, ]+\]|\(\d{4}\)", "", cell).split()) for cell in rows[0].rstrip("|").split("|")[-width:]]
        if width < 2 or not all(methods):
            return ""
        ranked = []
        for label, values in parsed:
            row = [f"{value} ({method})" for value, method in sorted(zip(values, methods), key=lambda item: float(item[0]))]
            ranked.append(f"{label}: " + (", ".join(row) if width < 5 else f"{', '.join(row[:2])} ... {', '.join(row[-2:])}"))
        return "Each row from lowest to highest: " + "; ".join(ranked)
    header = rows[0].strip("|").split("|")[1:]
    names = header if len(header) == width and all(header) else [f"value {i}" for i in range(1, width + 1)]
    ranges = []
    for i, name in enumerate(names):
        column = sorted(((values[i], label) for label, values in parsed), key=lambda item: float(item[0]))
        ranges.append(f"{name}: {column[0][0]} ({column[0][1]}) to {column[-1][0]} ({column[-1][1]})")
    return "Lowest and highest per column: " + "; ".join(ranges)


def _result_tables(markdown: str, max_chars: int = 2000) -> str:
    """Chép hai bảng kết quả đầu tiên, để người viết có số liệu thật thay vì tự suy ra.

    Bảng kết quả là bảng có từ 15 số thập phân; giới hạn độ dài vì Groq miễn phí từ chối prompt dài.
    """
    text = re.sub(r"<(?!br\b)[^>]+>|\*\*", "", markdown)
    text = re.sub(r"\[((?:\\.|[^\]\\])*)\]\([^)]*\)", r"\1", text).replace("\\[", "[").replace("\\]", "]")
    tables, captions = [], []
    for match in re.finditer(r"(?:^[ \t]*\|.*(?:\n|\Z)){3,}", text, re.MULTILINE):
        rows = []
        for row in match.group().strip().split("\n"):
            # Marker hay dồn nhiều hàng vào một ô bằng <br>
            cells = [[part.strip() for part in re.split(r"<br\s*/?>", cell)] for cell in row.strip().strip("|").split("|")]
            same = len({len(parts) for parts in cells}) == 1
            rows += zip(*cells) if same else [[" ".join(parts) for parts in cells]]
        rows = [f"|{'|'.join(row)}|" for row in rows if re.search(r"\w", "".join(row))]
        table = "\n".join(rows)
        nearby = [text[:match.start()].strip().split("\n")[-1].strip()[:300], text[match.end():].strip().split("\n")[0].strip()[:300]]
        # Chú thích có thể nằm dưới bảng, khi đó dòng phía trên là chú thích của bảng trước
        caption = next((line for line in nearby if re.match(r"\W*table\b", line, re.IGNORECASE) and line not in captions), "Table")
        captions.append(caption)
        if len(re.findall(r"\d\.\d", table)) < 15:
            continue
        if len("\n\n".join([*tables, caption, table])) <= max_chars:
            tables.append(f"{caption}\n{table}\n{_column_ranges(rows)}".strip())
        if len(tables) == 2:
            break
    return "\n\n".join(tables)


def analyze_with_retry(md_path: str, topic: str, metadata: dict, max_retries: int = 3) -> dict:
    """Phân tích paper với retry + fallback JSON rescue + backup LLM."""
    from src.agents.analyzer_agent import create_analyzer_agent
    from src.utils.llm_config import get_llm
    
    retryable_markers = (
        "timeout", "timed out", "invalid response",
        "none or empty", "apiconnectionerror",
        "connection timed out", "ollamaexception",
        "empty response", "ssl", "525",
    )
    
    # Đưa thẳng nội dung paper vào prompt thay vì cho agent gọi tool: sau lượt gọi tool,
    # CrewAI chèn "ignore all previous instructions" nên model quên topic và quy tắc.
    sections = read_paper_sections.run(markdown_path=md_path).get("sections")
    if not sections:
        raise ValueError(f"Không đọc được nội dung từ {md_path}")
    paper_text = "\n\n".join(f"## {name}\n{text}" for name, text in sections.items())
    # shortcut: Groq miễn phí nhận tối đa 7000 token mỗi phút, dùng gói trả phí thì bỏ giới hạn này
    backup_max_chars = 18000

    use_backup = False
    
    for attempt in range(max_retries):
        try:
            if attempt > 0:
                wait_time = 5
                print(f"[yellow]⏳ Retry lần {attempt+1}/{max_retries}, đợi {wait_time}s...[/]")
                time.sleep(wait_time)
                
                # 🚀 CHUYỂN QUA GROQ NGAY LẬP TỨC Ở LẦN THỨ 2
                if not use_backup:
                    print("[yellow]🤖 Ollama gặp lỗi, chuyển ngay sang dùng backup LLM (Groq)...[/]")
                    use_backup = True

            llm_tier = "backup" if use_backup else "primary"
            agent = create_analyzer_agent(llm=get_llm(llm_tier))

            task = Task(
                description=f"""
Analyze the academic paper between the PAPER markers.

=== PAPER START ===
{paper_text[:backup_max_chars] if use_backup else paper_text}
=== PAPER END ===

CRITICAL RULES:
1. Output ONLY a valid raw JSON object. NO markdown blocks. NO explanations.
2. paper_type is either 'research' or 'survey'.

CRITICAL CONTENT EXTRACTION RULES (MUST FOLLOW):
1. For `methodology.core_method`: If the paper is a survey, `core_method` MUST describe the specific taxonomy, framework, or categorization system proposed (e.g., "A taxonomy categorizing RAG into Naive, Advanced, and Modular paradigms"). DO NOT just write "Survey".
2. If a list field is truly not applicable, use an empty array [].

{_ANALYZER_SCHEMA_HINT}

STRICT LENGTH CONSTRAINTS (CRITICAL):
- methodology.core_method: MAX 200 characters
- research_problem.problem_statement: MAX 800 characters
- research_problem.motivation: MAX 500 characters
- methodology.technical_details: MAX 1000 characters
- key_findings.main_results: MAX 1000 characters
- key_findings.conclusions: MAX 1000 characters
- one_sentence_summary: MAX 300 characters
If the original text is longer, you MUST rewrite it concisely.

SCORING:
- relevance_score: how much this paper helps someone researching the topic "{topic}". Judge only the match with that topic, not the quality of the paper.
  * 9-10: the topic is the main subject of the paper.
  * 7-8: the paper covers a sub-area of the topic.
  * 4-6: the paper only touches on the topic.
  * 1-3: the paper is about a different subject; the topic is not discussed.
- novelty_score: 1-10, how new the contribution is compared with the prior work the paper describes.
""",
                expected_output="A clean, raw, valid JSON object matching the schema above.",
                agent=agent,
            )

            # === 🔥 FIX LỖI RÒ RỈ BỘ NHỚ: THÊM memory=False ===
            crew = Crew(
                agents=[agent], 
                tasks=[task], 
                verbose=False, 
                memory=False  # 🛑 Ép buộc tắt bộ nhớ đệm để cô lập dữ liệu giữa các paper
            )
            
            result = crew.kickoff()

            parsed_json = _extract_json_from_text(getattr(result, "raw", None) or str(result))
            if not isinstance(parsed_json, dict):
                raise ValueError("Invalid response from LLM call - None or empty.")

            parsed_json['experimental_setup'] = _extract_names(Path(md_path).read_text(encoding='utf-8'))
            parsed_json = _sanitize_analysis(parsed_json, metadata)
            if (parsed_json['research_problem']['problem_statement']
                    == parsed_json['methodology']['core_method']
                    == parsed_json['key_findings']['main_results'] == 'N/A'):
                raise ValueError("Invalid response from LLM call - JSON has no paper content.")

            PaperAnalysis.model_validate(parsed_json)
            return parsed_json

        except Exception as e:
            err_text = str(e).lower()
            if attempt < max_retries - 1 and any(marker in err_text for marker in retryable_markers):
                print(f"[yellow]⚠️ Lỗi tạm thời: {str(e)[:120]}[/]")
                release_ollama_vram()
                continue
            
            print(f"[red]❌ Hết lượt retry hoặc lỗi không thể khôi phục: {str(e)[:150]}[/]")
            raise

def analyze_node(state: ResearchState) -> dict:
    """Node 3: Phân tích Markdown thành JSON"""
    print(f"\n[bold cyan]🧠 [Analyze Node] Đang phân tích {len(state['markdown_paths'])} file...[/]\n")

    arxiv_metadata = {p['arxiv_id']: p.get('metadata') for p in state['search_results']}

    analyses = []
    for i, md_path in enumerate(state['markdown_paths']):
        print(f"  🔬 [{i+1}/{len(state['markdown_paths'])}] Đang phân tích: {os.path.basename(md_path)}")
        arxiv_id = os.path.basename(md_path).split('_')[0]
        ok = False

        try:
            markdown_text = Path(md_path).read_text(encoding='utf-8')

            metadata = arxiv_metadata.get(arxiv_id)
            if not metadata:
                # Không đọc được trang arXiv: title/năm đọc từ markdown. Tác giả đọc từ markdown
                # hay sai (tên trường, đề mục...), thà để trống còn hơn trích dẫn nhầm người.
                metadata = extract_metadata(markdown_text, filename=os.path.basename(md_path))
                metadata['authors'] = ['Unknown Author']
                metadata['title'] = metadata['title'] or f"ArXiv Paper {arxiv_id}"

            analysis_dict = analyze_with_retry(md_path, state['topic'], metadata)
            analysis_dict['arxiv_id'] = arxiv_id

            # LLM hay chép tên dataset/metric từ prompt hoặc tự nhớ: chỉ giữ tên có trong paper
            exp_setup = analysis_dict['experimental_setup']
            normalized_text = _normalize_name(markdown_text)
            # Dataset chỉ có trong mục Related Work (gồm cả mục con 2.1, 2.2) là của bài khác
            own_text = _normalize_name(re.sub(r"(?ims)^#+[^\n]*\brelated works?\W*$.*?(?=^#+ (?!\W*(?:<[^>]+>\W*)*\d+\.\d)|\Z)", "", markdown_text))
            for field in ['datasets', 'baselines', 'evaluation_metrics']:
                source_text = own_text if field == 'datasets' else normalized_text
                dropped = [n for n in exp_setup[field] if not _is_mentioned(n, source_text)]
                if dropped:
                    print(f"  [yellow]🗑️ Bỏ {field} không có trong paper: {dropped}[/]")
                    exp_setup[field] = [n for n in exp_setup[field] if n not in dropped]

            critical = analysis_dict['critical_analysis']
            critical['limitations'] = _uncovered(critical['limitations'], markdown_text)

            # Bảng trong bài khảo sát là kết quả của người khác
            analysis_dict['result_tables'] = _result_tables(markdown_text) if analysis_dict['paper_type'] == 'research' else ""

            analyses.append(analysis_dict)
            ok = True
            print(f"  [green]✅ Phân tích thành công![/]")

            try:
                save_paper_to_db(analysis_dict)
            except Exception as db_err:
                print(f"  [yellow]⚠️ Lỗi lưu vào Knowledge Base (không ảnh hưởng pipeline): {db_err}[/]")

        except Exception as e:
            print(f"  [red]❌ Lỗi node khi xử lý file: {str(e)[:100]}...[/]")
        _paper_done(arxiv_id, ok)

    if not analyses:
        return {"analyses": [], "status": "analyze_failed", "error_message": "Không có file paper nào được trích xuất thành công sang JSON."}

    return {"analyses": analyses, "status": "completed"}

def _retry_wait(error: Exception) -> float:
    """Groq ghi rõ phải chờ bao nhiêu giây khi hết hạn mức của phút này; lỗi khác thì chờ 2 giây."""
    match = re.search(r"try again in ([\d.]+)s", str(error))
    return float(match.group(1)) + 1 if match else 2


def _wrong_gains(review: str, source: str) -> List[str]:
    """Tìm câu ghi mức tăng "+3.9" mà hai số cùng câu không ra được và nguồn cũng không có; LLM hay trừ sai."""
    wrong = []
    for sentence in re.split(r"(?<!vs)\.\s+|\||\n", review):
        gains = re.findall(r"\+\s?(\d+\.\d+)", sentence)
        values = [float(v) for v in re.findall(r"(?<![\w.])\d+\.\d+", re.sub(r"\+\s?\d+\.\d+", "", sentence))]
        for gain in gains:
            if len(values) < 2 or re.search(rf"(?<![\d.]){re.escape(gain)}(?!\d)", source):
                continue
            if not any(abs(a - b - float(gain)) < 0.051 or (b and abs((a / b - 1) * 100 - float(gain)) < 0.051)
                       for a, b in permutations(values, 2)):
                wrong.append(f'"+{gain}" does not match the numbers in: "{sentence.strip()}". Recalculate it.')
    return wrong


def critique_node(state: ResearchState) -> dict:
    """Node đánh giá chất lượng bài Literature Review"""
    from src.utils.llm_config import get_llm

    print("\n[bold magenta]🧐 [Critic Node] Đang phản biện bài Literature Review...[/bold magenta]")
    
    # Lấy retry count hiện tại
    retry_count = state.get("retry_count", 0)
    
    source = format_analyses_for_llm(state["analyses"])
    prompt = f"""You are a strict peer reviewer. Check the Literature Review against the source facts it was written from.

[Source facts]:
{source}

[Literature Review]:
{state['literature_review'].split("## References")[0]}

Evaluate based on:
1. Citation Accuracy: Do [1], [2] correctly match the papers?
2. Hallucination Check: Are there claims not supported by the source facts?
3. Evidence rules the review had to follow:
{_EVIDENCE_RULES}

Output ONLY a valid JSON object with this exact structure:
{{"checks": "Your working, under 120 words: compare the numbers, names, counts and rankings in the review with the source facts, and write down only what looks wrong.", "is_valid": true/false, "score": 1-10, "feedback": "Only the issues still standing after your checks, no reasoning: at most 5, under 150 words, each quoting the wrong statement and the fact that contradicts it. If is_valid is true, write 'No issues found'."}}
Set is_valid to false only for a wrong citation, a statement the source facts contradict, or a broken evidence rule. Ignore wording, rounding and statements that are merely less detailed than the source."""

    # Critic hỏng không được làm mất bài viết, cũng không được tính là đã duyệt
    # Câu trả lời lan man bị cắt ở max_tokens thì hỏi lại. Lần hỏi lại thường phải chờ hạn mức phút của Groq,
    # nên lần bị từ chối vì hạn mức đếm riêng, không tính vào số câu trả lời
    critique, is_valid, error = {}, None, ""
    answers = refusals = 0
    while answers < 4:
        try:
            answer = get_llm("critic").call(prompt)
            answers += 1
            critique = _extract_json_from_text(answer) or {}
            # True/False là kết luận của Critic, None là chưa kiểm chứng được
            is_valid = {"true": True, "false": False}.get(str(critique.get("is_valid")).lower())
            if is_valid is not None:
                break
            error = "The critic did not return a usable verdict."
        except Exception as e:
            print(f"[yellow]⚠️ Critic gặp lỗi: {e}[/]")
            error = "The critic failed; the terminal window has the details."
            refusals += 1
            # Hết hạn mức của ngày thì chờ hàng chục phút, thử lại ngay là vô ích
            if "rate limit" not in str(e).lower() or "per day" in str(e).lower() or refusals == 6:
                break
            time.sleep(_retry_wait(e))

    if wrong_gains := _wrong_gains(state["literature_review"], source):
        notes = [str(critique.get("feedback") or "")] if is_valid is False else []
        critique["feedback"] = "\n".join([*notes, *wrong_gains]).strip()
        is_valid = False

    # Đo trên 4 bài đã biết đáp án, model local đánh trượt cả 4 kể cả 2 bài đúng: chỉ cho góp ý, không cho duyệt hay bắt sửa
    if is_valid is None:
        try:
            local = _extract_json_from_text(get_llm("primary").call(prompt)) or {}
            if local.get("feedback"):
                error += f" The local model commented instead. It often objects to correct text, so take this as a hint only: {local['feedback']}"
        except Exception as e:
            print(f"[yellow]⚠️ Model local cũng không nhận xét được: {e}[/]")

    critique_data = {
        "is_valid": is_valid,
        "score": critique.get("score"),
        "feedback": error if is_valid is None else critique.get("feedback") or "",
    }
    print(f"[magenta]📊 Critic Score: {critique_data['score']}/10 | Valid: {is_valid}[/magenta]")

    if is_valid is False and (retry_count + 1) <= MAX_REVISIONS:
        final_status = "needs_revision"
    else:
        final_status = "completed"
    
    return {
        "critique_result": critique_data,
        "retry_count": retry_count + 1,
        "status": final_status
    }


def format_analyses_for_llm(analyses: List[dict]) -> str:
    """Format danh sách analyses thành text dễ đọc cho LLM"""
    text = ""

    for i, analysis in enumerate(analyses, 1):
        metadata = analysis.get("metadata", {})
        methodology = analysis.get("methodology", {})
        key_findings = analysis.get("key_findings", {})
        critical = analysis.get("critical_analysis", {})
        exp_setup = analysis.get("experimental_setup", {})

        authors = metadata.get("authors", [])
        authors_text = ", ".join(authors[:3]) + (", et al" if len(authors) > 3 else "") if authors else "N/A"

        limitations = critical.get("limitations", [])
        limitations_text = ", ".join(limitations) if limitations else "N/A"

        datasets = exp_setup.get("datasets", [])
        datasets_text = ", ".join(datasets) if datasets else "Not specified"

        baselines = exp_setup.get("baselines", [])
        baselines_text = ", ".join(baselines) if baselines else "Not specified"

        metrics = exp_setup.get("evaluation_metrics", [])
        metrics_text = ", ".join(metrics) if metrics else "Not specified"

        text += f"""
--- Paper [{i}] ---
Title: {metadata.get('title', 'N/A')}
Year: {metadata.get('year', 'N/A')}
Authors: {authors_text}
Paper Type: {analysis.get('paper_type', 'N/A')}
Core Method: {methodology.get('core_method', 'N/A')}
Technical Details: {methodology.get('technical_details', 'N/A')}
Key Datasets: {datasets_text}
Baselines: {baselines_text}
Evaluation Metrics: {metrics_text}
Key Findings: {key_findings.get('main_results', 'N/A')}
Result Tables (copied from the paper):
{analysis.get('result_tables') or 'N/A'}
Possible Limitations (our own assessment, not stated by the authors): {limitations_text}
Relevance Score: {analysis.get('relevance_score') or 'N/A'}/10
"""

    return text

REPORTS_DIR = Path("data/reports")

# Dùng chung cho người viết, người sửa và critic
_EVIDENCE_RULES = """- Say that a method is better, faster, smaller or lower on a metric only if Key Findings or Result Tables show it for that metric and that baseline. Read the numbers first: for error, distance, time and memory, lower is better.
- Report mixed results as mixed. Quote the numbers when they are given. If another method clearly beats the paper's own method in a Result Table, name that method and its number.
- Never write "statistically significant" unless the source facts report a statistical test.
- Possible Limitations are our own assessment. Write "a possible limitation of [2] is ...", never "the authors note" or "[2] acknowledges".
- The source facts are only a summary of each paper. Never state that a paper does not test, consider, report or address something; the full paper may do it.
- The Strongest Competitor column names the best rival method from other work in the paper's Result Tables, with its number next to the number of the paper's own method. It may win or lose. Compare only methods of the same group (same backbone or model size), on the average column if there is one. The original, unmodified model (often called "Baseline") and variants of the paper's own method are not competitors. Write "not given" if the tables show no rival method."""


def _reword_unbacked_claims(review: str, analyses: List[dict]) -> str:
    """Sửa hai kiểu câu mà LLM vẫn viết dù prompt cấm: kiểm định thống kê không có, và gán nhận xét của mình cho tác giả."""
    if "statistically significant" not in format_analyses_for_llm(analyses).lower():
        review = re.sub(r"\bstatistically (significant)", r"\1", review, flags=re.IGNORECASE)
    cited = r"\[\d+\](?:(?:, and|,| and) \[\d+\])*"
    return re.sub(
        rf"(?:\bboth )?(?:\bthe authors(?: of {cited})?|{cited}) (?:also |themselves |explicitly )?(?:note|acknowledge|concede|admit|caution)s?\b",
        lambda match: "The analysis suggests" if match.group()[0] in "TB" else "the analysis suggests",
        review, flags=re.IGNORECASE)


def _with_references(review: str, analyses: List[dict]) -> str:
    """Viết lại mục References từ metadata thật, thay cho mục do LLM viết."""
    refs = []
    for i, analysis in enumerate(analyses, 1):
        meta = analysis["metadata"]
        authors = ", ".join(meta["authors"][:3]) + (", et al" if len(meta["authors"]) > 3 else "")
        refs.append(f"[{i}] {authors}. {meta['title']}. {meta['year']}. arXiv:{analysis['arxiv_id']}.")
    body = re.split(r'(?im)^[#*\d.\s]*References[*:\s]*$', review)[0].rstrip()
    return f"{_reword_unbacked_claims(body, analyses)}\n\n## References\n\n" + "\n\n".join(refs) + "\n"


def _is_cut_off(revised: str, previous: str) -> bool:
    """Bản sửa mất phần so với bản trước, hoặc dừng giữa câu trong khi bản trước thì không."""
    def shape(review):
        body = review.split("## References")[0].rstrip("*_ \n")
        return len(re.findall(r"(?m)^##? ", body)), body.endswith((".", "!", "?", ")", "|"))

    (sections, ended), (previous_sections, previous_ended) = shape(revised), shape(previous)
    return sections < previous_sections or (previous_ended and not ended)


def _write_review(task_description: str, expected_output: str, tiers=("creative", "primary")) -> str:
    """Gọi lần lượt các LLM trong `tiers` (Groq rồi Ollama). Raise lỗi cuối cùng nếu tất cả đều hỏng."""
    from src.utils.llm_config import get_llm

    transient = ("ssl", "timeout", "connection", "502", "503", "504", "apierror", "handshake",
                 "rate limit", "temporarily unavailable", "gateway")
    last_error = None
    for tier in tiers:
        name = {"creative": "Groq GPT-OSS 120B", "revision": "Groq GPT-OSS 120B", "primary": "Ollama Qwen"}[tier]
        for attempt in range(2):
            if attempt:
                wait = _retry_wait(last_error)
                print(f"[yellow]⏳ Thử lại với {name}, đợi {wait:.0f}s...[/]")
                time.sleep(wait)
            try:
                print(f"[cyan]🤖 Đang dùng {name}...[/]")
                agent = create_synthesizer_agent(llm=get_llm(tier))
                task = Task(description=task_description, expected_output=expected_output, agent=agent)
                text = str(Crew(agents=[agent], tasks=[task], verbose=False).kickoff()).strip()
                if not text:
                    raise ValueError("LLM trả về bài viết rỗng.")
                return text
            except Exception as e:
                last_error = e
                print(f"[yellow]⚠️ Lỗi với {name}: {str(e)[:200]}[/]")
                if not any(k in str(e).lower() for k in transient):
                    break
    raise last_error


def _save_review(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"[bold green]💾 Đã lưu Literature Review vào: {path}[/]")


def synthesize_node(state: ResearchState) -> dict:
    """Node 4: Tổng hợp Literature Review từ các paper đã phân tích.

    Nếu mọi LLM đều hỏng, trả về bản liệt kê phân tích thay vì làm mất kết quả.
    """
    analyses, topic = state["analyses"], state["topic"]
    print(f"\n[bold cyan]📝 [Synthesize Node] Đang viết Literature Review từ {len(analyses)} papers...[/]")

    # Mỗi lần chạy một file riêng, không ghi đè báo cáo cũ
    slug = re.sub(r'\W+', '_', topic.lower()).strip('_')[:50]
    report_path = REPORTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{slug}.md"
    papers_text = format_analyses_for_llm(analyses)

    task_description = f"""
You are provided with the analysis of {len(analyses)} academic papers related to the topic: "{topic}".

{papers_text}

YOUR TASK:
Write a comprehensive, deep, and scholarly Literature Review in Markdown format.

REQUIREMENTS (MUST FOLLOW STRICTLY):
1. **Introduction**: Introduce the topic, the importance of the reviewed papers, and the scope of the review.
2. **Thematic Analysis**: DO NOT just summarize each paper one by one. Group the papers by themes, methodologies, or evolution of the field. Compare and contrast their approaches in at least 2-3 detailed paragraphs.
3. **Comparison Table**: Create a Markdown table comparing the papers (Columns: Paper, Year, Core Method, Key Datasets, Main Results, Strongest Competitor).
4. **Research Gaps**: Identify 3 specific, critical research gaps based on the limitations of these papers. Use bullet points. Each gap has three parts: "A possible limitation of [n] is ...", why it matters, and an open question. Do not write what the papers leave out ("none of the papers ...", "[n] does not ...").
5. **Conclusion & Future Directions**: Summarize the current state of the art. Provide 3 specific, actionable recommendations for future research based on the identified gaps.
6. **Citations**: Use bracketed numbers [1], [2], [3] to cite the papers corresponding to their order in the input.
7. DO NOT write a References section. It is added automatically.

CRITICAL RULE:
- DO NOT hallucinate or invent information. Only use the facts provided in the text above.
{_EVIDENCE_RULES}
- If a paper is a survey, its datasets are the benchmarks it evaluated or discussed.

OUTPUT FORMAT:
Return ONLY the Markdown content of the Literature Review. Do not include any conversational text.
""".strip()

    expected_output = (
        "A comprehensive Literature Review in Markdown format with a comparison table, "
        "detailed research gaps, and actionable future recommendations."
    )

    try:
        review = _with_references(_write_review(task_description, expected_output), analyses)
        result = {"status": "completed"}
    except Exception as e:
        print("[red]❌ Không thể synthesize sau khi thử tất cả LLM.[/]")
        # Bảng số chép nguyên từ paper: chỉ dành cho LLM đọc, không đăng lại
        listing = format_analyses_for_llm([{**a, "result_tables": ""} for a in analyses])
        review = f"""# Literature Review: {topic}

> ⚠️ **Note**: The review could not be written because every language model failed.
> This is only a listing of the {len(analyses)} analyzed papers.

{listing}"""
        result = {"status": "fallback", "error_message": str(e)}

    _save_review(review, report_path)
    return {**result, "literature_review": review, "report_path": str(report_path)}


def revise_node(state: ResearchState) -> dict:
    """Sửa Literature Review hiện tại dựa trên feedback mới nhất của Critic.

    Node này không tăng retry_count. Số vòng revision được quản lý bởi
    critique_node để mỗi lần Critic đánh giá tương ứng với một quyết định route.
    """
    analyses = state.get("analyses", [])
    current_review = state.get("literature_review", "")
    critique_result = state.get("critique_result") or {}
    topic = state.get("topic", "Unknown Topic")

    print("\n[bold yellow]✏️ [Revision Node] Đang sửa Literature Review theo feedback của Critic...[/bold yellow]")

    if not current_review.strip():
        return {
            "literature_review": current_review,
            "status": "revision_failed",
            "error_message": "No existing Literature Review is available to revise.",
        }

    if not analyses:
        return {
            "literature_review": current_review,
            "status": "revision_failed",
            "error_message": "No source analyses are available to ground the revision.",
        }

    feedback_text = str(critique_result.get("feedback") or "No detailed feedback was provided.").strip()

    def task_description(sources):
        return f"""
You are revising an existing scholarly Literature Review about: "{topic}".

SOURCE PAPER ANALYSES:
{format_analyses_for_llm(sources)}

CURRENT LITERATURE REVIEW:
{current_review.split("## References")[0]}

CRITIC FEEDBACK:
{feedback_text}

YOUR TASK:
Revise the CURRENT LITERATURE REVIEW so that it resolves every issue identified by the Critic.

REVISION REQUIREMENTS (MUST FOLLOW STRICTLY):
1. Fix every issue explicitly identified in the Critic feedback.
2. Preserve correct content that does not need modification; do not rewrite sections gratuitously.
3. Every factual claim must be supported by the SOURCE PAPER ANALYSES above.
4. Do not invent facts, datasets, metrics, results, limitations, citations, or references.
{_EVIDENCE_RULES}
5. Keep citation numbering [1], [2], [3] aligned with the source-paper order above.
6. Keep the complete Literature Review structure, including Introduction, Thematic Analysis,
   Comparison Table, Research Gaps, and Conclusion & Future Directions.
7. DO NOT write a References section. It is added automatically.
8. Return the COMPLETE revised Literature Review, not a patch, diff, explanation, or summary.

OUTPUT FORMAT:
Return ONLY the revised Markdown Literature Review. Do not include conversational text.
""".strip()

    expected_output = (
        "The complete revised Literature Review in Markdown format, with all critic feedback resolved "
        "and every claim grounded in the supplied source analyses."
    )

    # Có Groq thì không để model nhỏ viết lại bài của model lớn: thà giữ bản trước khi sửa
    tiers = ("revision",) if os.getenv("GROQ_API_KEY") else ("primary",)
    try:
        try:
            text = _write_review(task_description(analyses), expected_output, tiers)
        except Exception as e:
            if "request too large" not in str(e).lower():
                raise
            # Groq cộng thêm 400-2400 token tùy lúc nên không tính trước được; góp ý của Critic đã ghi số đúng
            print("[yellow]✂️ Prompt quá dài với Groq, gửi lại không kèm bảng số...[/]")
            note = "Left out to save space. Keep every number of the current review that the Critic does not object to."
            text = _write_review(task_description([{**a, "result_tables": note} for a in analyses]), expected_output, tiers)
        revised_review = _with_references(text, analyses)
        if _is_cut_off(revised_review, current_review):
            raise ValueError("The revised review was cut off.")
    except Exception as e:
        print("[red]❌ Không thể revise Literature Review sau khi thử tất cả LLM.[/]", e)
        return {"literature_review": current_review, "status": "revision_failed", "error_message": str(e)}

    _save_review(revised_review, Path(state["report_path"]))
    return {"literature_review": revised_review, "status": "revised", "error_message": ""}
