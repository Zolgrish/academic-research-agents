from pathlib import Path
import re
import os
import json
from typing import List
from rich import print
from crewai import Task, Crew
import httpx
import time

from src.graph.state import ResearchState
from src.agents.search_agent import search_agent
from src.agents.critic_agent import critic_agent
from src.tools.pdf_parser_tool import download_pdf_tool, parse_pdf_tool
from src.models.paper_analysis import PaperAnalysis
from src.tools.paper_reader_tool import extract_metadata
from src.agents.synthesizer_agent import create_synthesizer_agent
from src.utils.knowledge_base import save_paper_to_db

MAX_REVISIONS = 2

def release_ollama_vram():
    """Giải phóng VRAM của Ollama"""
    try:
        httpx.post("http://localhost:11434/api/generate", json={
            "model": "qwen2.5:14b-instruct-q5_K_M",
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


def _sanitize_analysis(parsed_json: dict, md_path: str) -> dict:
    """Sửa các lỗi validation phổ biến trước khi pass qua PaperAnalysis.
    Đã nâng cấp Guardrail chặn lỗi min_items=1 và min_length của Pydantic.
    """
    import re as _re
    from pathlib import Path as _Path

    metadata = parsed_json.get('metadata', {}) or {}
    md_file = _Path(md_path)

    # === Fix title ===
    title = metadata.get('title')
    if not isinstance(title, str):
        if isinstance(title, list):
            title = ' '.join(str(t) for t in title if t)
        elif title is None:
            title = ''
        else:
            title = str(title)
    metadata['title'] = title.strip() or md_file.stem

    # === Fix authors (Tích hợp bộ lọc rác & Deep Extraction) ===
    authors = metadata.get('authors', [])
    if not isinstance(authors, list):
        authors = [str(authors)] if authors else []
    else:
        authors = [str(a) for a in authors if a]

    # 1. Mở rộng danh sách từ khóa học thuật rác để chặn đứng bốc nhầm tên
    academic_blacklist = [
        'abstract', 'introduction', 'proceedings', 'ieee', 'arxiv', 'university', 
        'institute', 'school', 'department', 'editorial', 'concepts', 'systems', 
        'reference', 'format', 'permission', 'association', 'computing', 'machinery',
        'information', 'digital', 'library', 'research', 'center', 'laboratory'
    ]
    
    clean_authors = []
    for a in authors:
        a_clean = _re.sub(r'[*†\d\s\(\)]+$', '', a).strip()
        if any(k in a_clean.lower() for k in academic_blacklist):
            continue
        if a_clean:
            clean_authors.append(a_clean)
            
    authors = clean_authors

    # 2. FALLBACK: Tự động Deep Extraction nếu trống
    if not authors or any(k in ''.join(authors).lower() for k in ['unknown', 'paper']):
        try:
            if md_file.exists():
                head_text = md_file.read_text(encoding='utf-8')[:2500]
                processed_lines = []
                for line in head_text.split('\n'):
                    if line.isupper() and len(line.strip()) > 3:
                        processed_lines.append(line.title())
                    else:
                        processed_lines.append(line)
                raw_clean = '\n'.join(processed_lines)
                
                discovered_names = _re.findall(r'[A-Z][a-z]+(?:[-][A-Z][a-z]+)?(?:\s+[A-Z](?:\.|\b))?(?:\s+[A-Z][a-z]+(?:[-][A-Z][a-z]+)?)+', raw_clean)
                
                valid_extracted = []
                for name in discovered_names:
                    if not any(k in name.lower() for k in academic_blacklist) and len(name.strip()) > 4:
                        valid_extracted.append(name.strip())
                
                if valid_extracted:
                    authors = valid_extracted
                    print(f"   [bold green]✅ Deep extraction recovered true authors: {authors}[/]")
        except Exception as e:
            print(f"   [yellow]⚠️ Deep extraction failed in sanitizer: {e}[/]")

    if not authors:
        authors = ['Unknown Author']
    metadata['authors'] = authors

    # === Fix year & venue ===
    year = metadata.get('year')
    if not isinstance(year, int) or year < 1900 or year > 2100:
        fn_match = _re.search(r'^(\d{2})\d{2}\.', md_file.name)
        year = 2000 + int(fn_match.group(1)) if fn_match else 2024
    metadata['year'] = year

    venue = metadata.get('venue')
    if not isinstance(venue, str) or not venue:
        metadata['venue'] = 'arXiv'

    parsed_json['metadata'] = metadata

    # === Fix citation_key ===
    ck = parsed_json.get('citation_key', '')
    ck_pattern = r'^[a-zA-Z]+\d{4}[a-zA-Z0-9]*$'
    if not isinstance(ck, str) or not _re.match(ck_pattern, ck) or any(k in ck.lower() for k in ['information', 'unknown', 'paper']):
        first_author = authors[0] if authors else 'paper'
        first_author_clean = _re.sub(r'[^a-zA-Z\s]', '', first_author).strip()
        first_author_clean = _re.sub(r'\s+[a-z]$', '', first_author_clean)
        
        if first_author_clean:
            tokens = first_author_clean.split()
            last_name = tokens[-1].lower() if tokens else 'paper'
        else:
            last_name = 'paper'
            
        parsed_json['citation_key'] = f"{last_name}{year}"
        print(f"   [cyan]🔧 Auto-fixed citation_key: {ck} -> {parsed_json['citation_key']}[/]")

    # === Fix paper_type ===
    if parsed_json.get('paper_type') not in ['research', 'survey']:
        title_lower = (metadata.get('title') or '').lower()
        parsed_json['paper_type'] = 'survey' if any(
            k in title_lower for k in ['survey', 'review', 'overview', 'taxonomy']
        ) else 'research'

    # === GUARDRAILS: FIX CÁC MẢNG BẮT BUỘC (Chặn đứng lỗi min_items=1) ===
    
    # 1. Khắc phục Methodology Key Components
    if 'methodology' not in parsed_json or not isinstance(parsed_json['methodology'], dict):
        parsed_json['methodology'] = {}
    mc_arr = parsed_json['methodology'].get('key_components', [])
    if not isinstance(mc_arr, list): mc_arr = [str(mc_arr)] if mc_arr else []
    mc_arr = [str(i).strip() for i in mc_arr if i]
    if not mc_arr:
        mc_arr = ["Core architectural pipeline framework component."]
    parsed_json['methodology']['key_components'] = mc_arr[:15]

    # 2. Khắc phục Critical Analysis (strengths, limitations, potential_applications)
    if 'critical_analysis' not in parsed_json or not isinstance(parsed_json['critical_analysis'], dict):
        parsed_json['critical_analysis'] = {}
    for critical_field in ['strengths', 'limitations', 'potential_applications']:
        c_arr = parsed_json['critical_analysis'].get(critical_field, [])
        if not isinstance(c_arr, list): c_arr = [str(c_arr)] if c_arr else []
        c_arr = [str(i).strip() for i in c_arr if i]
        if not c_arr:
            # Bơm text cứu cánh để tránh sập Pydantic schema
            c_arr = [f"Detail not explicitly highlighted in the currently analyzed document sections."]
        parsed_json['critical_analysis'][critical_field] = c_arr[:8]

    # 3. Đảm bảo cấu trúc an toàn cho Experimental Setup (Tránh trường hợp trả về rác hoặc rỗng)
    if 'experimental_setup' not in parsed_json or not isinstance(parsed_json['experimental_setup'], dict):
        parsed_json['experimental_setup'] = {"datasets": [], "baselines": [], "evaluation_metrics": []}
    else:
        for exp_field in ['datasets', 'baselines', 'evaluation_metrics']:
            val = parsed_json['experimental_setup'].get(exp_field)
            if not isinstance(val, list):
                parsed_json['experimental_setup'][exp_field] = [str(val)] if val else []

    # === GUARDRAILS: FIX MAX_LENGTH & MIN_LENGTH CHO STRING FIELDS ===
    max_lengths = {
        ('research_problem', 'problem_statement'): 800,
        ('research_problem', 'motivation'): 500,
        ('methodology', 'core_method'): 200,
        ('methodology', 'technical_details'): 1000,
        ('key_findings', 'main_results'): 1000,
        ('key_findings', 'conclusions'): 1000,
    }
    
    min_lengths = {
        ('research_problem', 'problem_statement'): 30,
        ('research_problem', 'motivation'): 20,
        ('methodology', 'technical_details'): 50,
        ('key_findings', 'main_results'): 30,
        ('key_findings', 'conclusions'): 30,
    }

    for (section, field), max_len in max_lengths.items():
        if section in parsed_json and isinstance(parsed_json[section], dict):
            val = parsed_json[section].get(field)
            val_str = str(val or '').strip()
            
            # Xử lý nếu chuỗi quá ngắn (Dưới ngưỡng min_length của schema)
            min_len = min_lengths.get((section, field), 0)
            if len(val_str) < min_len:
                padding_text = " This description has been automatically normalized to comply with schema constraints."
                while len(val_str) < min_len:
                    val_str += padding_text
            
            # Hàm _smart_truncate giả định có sẵn trong hệ thống của bạn
            parsed_json[section][field] = _smart_truncate(val_str, max_len)

    # === Fix one_sentence_summary ===
    oss = parsed_json.get('one_sentence_summary')
    oss_str = str(oss or '').strip()
    if len(oss_str) < 10:
        oss_str = f"A comprehensive academic overview analyzing the core methods and findings of {metadata['title']}."
    parsed_json['one_sentence_summary'] = _smart_truncate(oss_str, 300)

    # === Fix scores ===
    for score_field in ['relevance_score', 'novelty_score']:
        val = parsed_json.get(score_field)
        try:
            if isinstance(val, (str, float)):
                val = int(float(val))
        except Exception:
            val = None

        if not isinstance(val, int) or val < 1 or val > 10:
            parsed_json[score_field] = 5  
        else:
            parsed_json[score_field] = val  

    return parsed_json

def _force_coerce_to_schema(parsed_json: dict, md_path: str) -> dict:
    """Ép buộc coerce mọi field để pass schema. Trả về dict kể cả khi validate vẫn fail."""
    parsed_json = _sanitize_analysis(parsed_json, md_path)

    defaults = {
        'research_problem': {'problem_statement': 'N/A', 'motivation': 'N/A'},
        # FIX 1: Đổi [] thành ['N/A'] vì schema yêu cầu min_items=1 cho key_components
        'methodology': {'core_method': 'N/A', 'key_components': ['N/A'], 'technical_details': 'N/A'},
        'experimental_setup': {'datasets': [], 'baselines': [], 'evaluation_metrics': []}, # Chỗ này [] ok vì schema không bắt min_items=1
        'key_findings': {'main_results': 'N/A', 'conclusions': 'N/A'},
        'critical_analysis': {'strengths': ['N/A'], 'limitations': ['N/A'], 'potential_applications': ['N/A']},
    }
    
    for key, default in defaults.items():
        if not isinstance(parsed_json.get(key), dict):
            parsed_json[key] = default
        else:
            for k, v in default.items():
                val = parsed_json[key].get(k)
                
                # FIX 2: Bắt toàn bộ các trường hợp rác: Thiếu key, hoặc bằng None, hoặc chuỗi rỗng "", hoặc mảng rỗng []
                if k not in parsed_json[key] or val is None or val == "" or val == []:
                    parsed_json[key][k] = v
                
                # PHÒNG VỆ THÊM: Nếu schema yêu cầu List (như v là list) nhưng LLM lỡ trả về chuỗi đơn dạng string "N/A"
                if isinstance(v, list) and isinstance(parsed_json[key][k], str):
                    if parsed_json[key][k].strip():
                        parsed_json[key][k] = [parsed_json[key][k]] # Khóa chuỗi đó vào trong list
                    else:
                        parsed_json[key][k] = v # Nếu là chuỗi rỗng dấu cách thì lấy default v

    try:
        PaperAnalysis.model_validate(parsed_json)
    except Exception as e:
        print(f"[yellow]⚠️ Schema validation vẫn thất bại sau coerce (trả về best-effort): {str(e)[:150]}[/]")
        # Vẫn trả về dict — downstream code truy cập key an toàn vì đã có defaults

    return parsed_json

def clean_author_name(name: str) -> str:
    if not name:
        return ""
    # Xóa các ký tự affiliation kiểu " a", " b", " a,c" ở cuối tên
    name = re.sub(r'\s+[a-zA-Z](?:,[a-zA-Z])*$', '', str(name))
    # Xóa các dấu câu, ký tự đặc biệt như *, ?, ., , ở đầu/cuối
    name = re.sub(r'^[^\w]+|[^\w]+$', '', name)
    return name.strip()

def extract_arxiv_papers(text: str) -> List[dict]:
    """Quét text output của Agent để tìm các ID arXiv và chuẩn hóa thành URL PDF"""
    ids = re.findall(r"arxiv\.org/(?:abs|pdf)/([\d\.]+)", text)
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


# ==========================================
# LANGGRAPH NODES
# ==========================================
def search_node(state: ResearchState) -> dict:
    """Node 1: Tìm kiếm papers và extract URLs thông minh"""
    print(f"\n[bold cyan]🔍 [Search Node] Đang tìm papers về: {state['topic']}[/]\n")

    task = Task(
        description=f"""Find 3 recent and important academic papers about: '{state['topic']}'.
        You MUST include the direct arXiv URLs (format: https://arxiv.org/pdf/xxxx.xxxxx or https://arxiv.org/abs/xxxx.xxxxx) for each paper.
        Return the result as a numbered list.""",
        expected_output="A numbered list of 3 papers with their titles and arXiv URLs.",
        agent=search_agent,
    )
    crew = Crew(agents=[search_agent], tasks=[task], verbose=False)
    result = crew.kickoff()

    raw_text = str(result)
    papers = extract_arxiv_papers(raw_text)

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

    release_ollama_vram()

    parsed_paths = []
    for paper in state['search_results']:
        url = paper['url']
        print(f"  ⬇️ Đang xử lý: {paper.get('arxiv_id', url)}")

        try:
            pdf_path = download_pdf_tool.run(url=url)
            if "Error" in str(pdf_path) or not os.path.exists(str(pdf_path)):
                print(f"  [red]❌ Lỗi download: {pdf_path}[/]")
                continue

            md_path = parse_pdf_tool.run(pdf_path=str(pdf_path))
            if "Error" in str(md_path) or not os.path.exists(str(md_path)):
                print(f"  [red]❌ Lỗi parse: {md_path}[/]")
                continue

            parsed_paths.append(str(md_path))
            print(f"  [green]✅ Đã lưu Markdown: {os.path.basename(md_path)}[/]")
        except Exception as e:
            print(f"  [red]❌ Exception khi xử lý {url}: {e}[/]")
            continue

    if not parsed_paths:
        return {"markdown_paths": [], "status": "parse_failed", "error_message": "No papers parsed successfully"}

    return {"markdown_paths": parsed_paths, "status": "parsed"}


# === JSON SCHEMA cho Analyzer (thay thế output_pydantic) ===
_ANALYZER_SCHEMA_HINT = """
Example of the expected JSON format (DO NOT copy these placeholder words into output):
{
  "paper_type": "research",
  "metadata": {
    "title": "string (the actual paper title)",
    "authors": ["Author Name 1", "Author Name 2"],
    "year": 2024,
    "venue": "string"
  },
  "research_problem": {
    "problem_statement": "Extract the real problem statement from the paper text here...",
    "motivation": "Extract motivation here..."
  },
  "methodology": {
    "core_method": "string",
    "key_components": ["component 1", "component 2"],
    "technical_details": "string"
  },
  "experimental_setup": {
    "datasets": ["dataset 1"],
    "baselines": ["baseline 1"],
    "evaluation_metrics": ["metric 1"]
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
  "one_sentence_summary": "string",
  "citation_key": "string"
}
"""

def analyze_with_retry(md_path: str, max_retries: int = 3):
    """Phân tích paper với retry + fallback JSON rescue + backup LLM."""
    from src.agents.analyzer_agent import create_analyzer_agent
    from src.utils.llm_config import get_llm
    from crewai import Task, Crew  # Đảm bảo đã import đầy đủ
    import time
    
    retryable_markers = (
        "timeout", "timed out", "invalid response",
        "none or empty", "apiconnectionerror",
        "connection timed out", "ollamaexception",
        "empty response", "ssl", "525",
    )
    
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

            # === 🔥 FIX LỖI ĐƯỜNG DẪN BIẾN {md_path} VÀ HƯỚNG DẪN TOOL ===
            task = Task(
                description=f"""
Read and analyze the academic paper located at: {md_path}.

CRITICAL TOOL RULE:
- Use ONLY the 'Read Paper Sections' tool.
- You MUST explicitly pass the argument markdown_path='{md_path}' when calling this tool.

CRITICAL RULES:
1. Output ONLY a valid raw JSON object. NO markdown blocks. NO explanations.
2. citation_key MUST match pattern: ^[a-zA-Z]+\\d{{4}}[a-zA-Z0-9]*$ (e.g. "lewis2020rag")
3. metadata.title MUST be a string (not null, not list).
4. paper_type is either 'research' or 'survey'.

CRITICAL CONTENT EXTRACTION RULES (MUST FOLLOW):
1. For `metadata.authors`: You MUST extract up to 5 real authors. If the text lists many authors, provide the first 5. Do not stop at 1 or 2 unless there are actually only 1 or 2 authors.
2. For `methodology.core_method`: If the paper is a survey, `core_method` MUST describe the specific taxonomy, framework, or categorization system proposed (e.g., "A taxonomy categorizing RAG into Naive, Advanced, and Modular paradigms"). DO NOT just write "Survey".
3. For `experimental_setup.evaluation_metrics`: If the paper has experiments, you MUST extract the metrics used (e.g., "Exact Match (EM)", "BLEU", "Rouge-L", "F1"). Look carefully in the results or experimental setup sections. Do not leave it empty if metrics are mentioned.
4. If a field is truly not applicable (e.g., a survey has no experiments), then you may use an empty array [].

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

            if result is None:
                raise ValueError("Invalid response from LLM call - None or empty.")

            raw_text = ""
            if hasattr(result, "raw") and result.raw:
                raw_text = result.raw
            elif hasattr(result, "text") and result.text:
                raw_text = result.text
            elif hasattr(result, "pydantic") and result.pydantic:
                parsed = result.pydantic.model_dump()
                return parsed
            else:
                raw_text = str(result)

            parsed_json = _extract_json_from_text(raw_text)
            if parsed_json and isinstance(parsed_json, dict):
                parsed_json = _sanitize_analysis(parsed_json, md_path)
                try:
                    PaperAnalysis.model_validate(parsed_json)
                    return parsed_json
                except Exception as schema_err:
                    print(f"[yellow]⚠️ JSON parse được nhưng chưa pass schema: {str(schema_err)[:200]}[/]")
                    try:
                        return _force_coerce_to_schema(parsed_json, md_path)
                    except Exception:
                        return parsed_json

            raise ValueError("Invalid response from LLM call - None or empty.")

        except Exception as e:
            err_text = str(e).lower()
            if attempt < max_retries - 1 and any(marker in err_text for marker in retryable_markers):
                print(f"[yellow]⚠️ Lỗi tạm thời: {str(e)[:120]}[/]")
                release_ollama_vram()
                continue
            
            print(f"[red]❌ Hết lượt retry hoặc lỗi không thể khôi phục: {str(e)[:150]}[/]")
            raise

def analyze_node(state: ResearchState) -> dict:
    """Node 3: Phân tích Markdown thành JSON (Đã tối ưu hóa hiệu năng & Tự sửa lỗi Survey)"""
    print(f"\n[bold cyan]🧠 [Analyze Node] Đang phân tích {len(state['markdown_paths'])} file...[/]\n")

    # === 1. ĐƯA HÀM KIỂM TRA AUTHOR RA NGOÀI VÒNG LẶP ĐỂ TỐI ƯU HIỆU NĂNG ===
    def is_fake_author(name, title=''):
        if not name or not isinstance(name, str):
            return True
        name_str = str(name).strip()
        name_lower = name_str.lower().strip()
        if not name_lower:
            return True

        # Blacklist các cụm từ LLM thường hallucinate từ title
        fake_keywords = [
            'author name', 'augmented generation', 'retrieval augmented',
            'retrieval-augmented', 'survey paper', 'research paper',
            'et al', 'unknown author', 'unknown', 'n/a', 'none',
            'large language', 'language model', 'machine learning',
            'artificial intelligence', 'natural language', 'deep learning',
            'neural network', 'computer science', 'paper title',
            'comprehensive survey', 'systematic review', 'literature review',
            'future direction', 'current landscape', 'state of the art',
            'rag model', 'rag system', 'rag framework', 'rag architecture',
            'knowledge intensive', 'knowledge-intensive',
            'question answering', 'open domain', 'open-domain',
            'fact checking', 'fact-checking',
            'independent researcher', 'united states',
            'additional key words', 'key words', 'ccs concepts'
        ]
        for kw in fake_keywords:
            if kw in name_lower:
                return True

        # Tên người thường có từ 2 đến 6 từ
        words = name_lower.split()
        if len(words) < 2 or len(words) > 6:
            return True

        # Kiểm tra tên tổ chức/địa danh
        org_keywords = [
            'center', 'centre', 'research', 'national', 'computational',
            'laboratory', 'lab', 'institute', 'university', 'department',
            'school', 'college', 'ministry', 'agency', 'organization',
            'corporation', 'company', 'foundation', 'academy',
            'hospital', 'clinic', 'inc', 'ltd', 'gmbh', 'independent', 
            'researcher', 'united', 'states', 'usa', 'facebook', 'google'
        ]
        if any(k in name_lower for k in org_keywords):
            return True

        # Mỗi từ phải có chữ cái thường
        for word in words:
            clean_word = re.sub(r'[^a-zA-Z\-]', '', word)
            if not clean_word:
                continue  
            if len(clean_word) <= 2:
                continue
            if clean_word.isupper() or not any(c.islower() for c in clean_word):
                return True

        # Nếu tên gần như trùng hoàn toàn với một cụm trong title
        if title:
            title_lower = title.lower()
            title_words = title_lower.split()
            overlap_count = 0
            for nw in words:
                if len(nw) > 2 and nw in title_words:
                    overlap_count += 1
            if overlap_count >= 2 and overlap_count >= len(words) - 1:
                return True

        # Kiểm tra các từ vựng KHÔNG PHẢI TÊN NGƯỜI
        non_name_keywords = [
            'language', 'processing', 'generation', 'model', 'models', 'learning', 
            'intelligence', 'network', 'networks', 'computer', 'science', 'data',
            'algorithm', 'algorithms', 'system', 'systems', 'survey', 'review', 'research',
            'natural', 'large', 'machine', 'deep', 'neural', 'knowledge',
            'question', 'answering', 'open', 'domain', 'fact', 'checking',
            'retrieval', 'augmented', 'additional', 'key', 'words', 'phrases',
            'query', 'reformulation', 'context', 'filtering', 
            'hallucination', 'mitigation', 'reranking', 'multi-hop', 
            'reasoning', 'robustness', 'dynamic', 'evaluation', 
            'benchmarks', 'federated', 'faithfulness', 'efficiency', 
            'optimization', 'document', 'ranking', 'llm', 'alignment', 
            'open-domain', 'architectures', 'enhancements', 'frontiers',
            'acm', 'tois', 'preprint', 'as', 'is', 'are', 'by', 'for', 
            'from', 'to', 'in', 'on', 'with', 'this', 'that', 'these', 
            'those', 'we', 'our', 'us', 'evolves', 'demand', 'increasing',
            'hybrid', 'approach', 'approaches', 'framework', 'frameworks',
            'method', 'methods', 'methodology', 'techniques', 'technique'
        ]
        non_name_count = sum(1 for w in words if w in non_name_keywords)
        if non_name_count >= 2:
            return True

        return False

    analyses = []
    for i, md_path in enumerate(state['markdown_paths']):
        print(f"  🔬 [{i+1}/{len(state['markdown_paths'])}] Đang phân tích: {os.path.basename(md_path)}")

        if i > 0:
            print("[yellow]⏳ Đợi GPU ổn định...[/]")
            time.sleep(2)

        try:
            analysis_dict = analyze_with_retry(md_path, max_retries=3)

            if analysis_dict:
                # === 2. ĐỌC FILE MỘT LẦN DUY NHẤT ĐỂ TÁI SỬ DỤNG ===
                markdown_text = Path(md_path).read_text(encoding='utf-8')
                original_meta = extract_metadata(markdown_text, filename=os.path.basename(md_path))

                # Đảm bảo an toàn chống KeyError cấu trúc JSON
                meta_dict = analysis_dict.setdefault('metadata', {})

                # Kiểm tra & sửa đổi Title
                agent_title = meta_dict.get('title', '')
                orig_title = original_meta.get('title', '')

                title_suspicious_patterns = [
                    r'<sup>', r'<sub>', r'<span', r'</',
                    r'^[A-Z][a-z]+,\s+[A-Z][a-z]+',  # "Gao, Yunfan" pattern
                    r'\d+\s+authors', r'et al\.?$'
                ]
                is_title_garbage = (
                    not agent_title
                    or any(re.search(p, agent_title) for p in title_suspicious_patterns)
                    or len(agent_title.split(',')) >= 3  # Có nhiều dấu phẩy = author list
                )

                if orig_title and (is_title_garbage or
                    not agent_title
                    or re.fullmatch(r'\{\d+\}-+', agent_title.strip())
                    or len(set(agent_title.lower().split()) & set(orig_title.lower().split())) / max(len(agent_title.split()), len(orig_title.split()), 1) < 0.5
                ):
                    print(f"  [yellow]⚠️ Title hallucination detected! Using original title.[/]")
                    meta_dict['title'] = orig_title

                # Kiểm tra & sửa đổi Year
                agent_year = meta_dict.get('year')
                orig_year = original_meta.get('year')
                if agent_year and orig_year and abs(agent_year - orig_year) > 2:
                    print(f"  [yellow]⚠️ Year mismatch! Agent={agent_year}, Original={orig_year}. Using original.[/]")
                    meta_dict['year'] = orig_year

                # Lọc danh sách tác giả
                agent_authors = meta_dict.get('authors', [])
                orig_authors = original_meta.get('authors', [])

                current_title = meta_dict.get('title', '') or orig_title

                # Áp dụng hàm clean_author_name cho mọi tên tác giả trước khi filter
                agent_authors = [clean_author_name(a) for a in agent_authors]
                orig_authors = [clean_author_name(a) for a in orig_authors]

                filtered_agent_authors = [a for a in agent_authors if a and not is_fake_author(a, current_title)]
                filtered_orig_authors = [a for a in orig_authors if a and not is_fake_author(a, current_title)]

                # Chiến lược chọn tác giả
                if filtered_orig_authors:
                    if len(filtered_agent_authors) < len(filtered_orig_authors):
                        print(f"  [yellow]⚠️ LLM missed authors. Using reliable markdown authors: {filtered_orig_authors}[/]")
                    meta_dict['authors'] = filtered_orig_authors[:5]
                    final_authors = filtered_orig_authors[:5]
                elif filtered_agent_authors and filtered_agent_authors != ['Unknown Author']:
                    meta_dict['authors'] = filtered_agent_authors
                    final_authors = filtered_agent_authors
                else:
                    # Tuyển chọn sâu (Sử dụng biến markdown_text đã đọc ở trên, không đọc lại file)
                    print(f"  [yellow]⚠️ Both agent and original authors hallucinated/missing! Attempting deep extraction...[/]")
                    deep_authors = []
                    lines = markdown_text.splitlines()
                    org_keywords_deep = ['center', 'centre', 'research', 'national', 'computational', 'laboratory', 'lab', 'institute', 'university', 'department', 'school', 'college', 'corporation', 'company']
                    
                    for line in lines[:50]:
                        raw = line.strip()
                        if not raw or '@' in raw:
                            continue
                        lower = raw.lower()
                        if any(k in lower for k in ['abstract', 'keywords', 'introduction', 'references', 'figure', 'table']):
                            continue
                        raw_clean = re.sub(r'</?sup>', '', raw)
                        raw_clean = re.sub(r'</?sub>', '', raw_clean)
                        if raw_clean.isupper():
                            raw_clean = raw_clean.title()
                        raw_clean = raw_clean.replace('*', '').replace('#', '')
                        raw_clean = re.sub(r'\([^)]*\)', '', raw_clean)
                        raw_clean = re.sub(r'[^a-zA-Z,;\s\.\-]', '', raw_clean) 
                        
                        names = re.findall(r'[A-Z][a-z]+(?:[-][A-Z][a-z]+)?(?:\s+[A-Z](?:\.|\b))?(?:\s+[A-Z][a-z]+(?:[-][A-Z][a-z]+)?)+', raw_clean)
                        if names:
                            names = [n for n in names if not any(k in n.lower() for k in org_keywords_deep)]
                            names = [n for n in names if len(n.split()) >= 2]
                            names = [n for n in names if not is_fake_author(n, current_title)]
                            if len(names) >= 1:
                                deep_authors = names[:5]
                                break
                    
                    if deep_authors:
                        print(f"  [green]✅ Deep extraction found authors: {deep_authors}[/]")
                        meta_dict['authors'] = deep_authors
                        final_authors = deep_authors
                    else:
                        print(f"  [red]❌ Deep extraction failed. Using 'Unknown Author'.[/]")
                        meta_dict['authors'] = ['Unknown Author']
                        final_authors = ['Unknown Author']

                # Sửa đổi citation_key dựa trên tác giả cuối cùng
                citation_key = analysis_dict.get('citation_key', '')
                first_author = final_authors[0] if final_authors else 'paper'
                last_name = re.sub(r'[^a-zA-Z]', '', first_author.split()[-1] if ' ' in first_author else first_author).lower()
                if last_name and not citation_key.lower().startswith(last_name):
                    new_ck = f"{last_name}{orig_year or 2024}"
                    print(f"  [cyan]🔧 Auto-fixed citation_key: {citation_key} -> {new_ck}[/]")
                    analysis_dict['citation_key'] = new_ck

                # === 3. BỔ SUNG CƠ CHẾ TỰ SỬA LỖI (SELF-CORRECTION) DÀNH CHO BÀI SURVEY ===
                is_survey_paper = analysis_dict.get('paper_type') == 'survey' or any(k in current_title.lower() for k in ["survey", "review", "overview", "taxonomy"])
                
                if is_survey_paper:
                    analysis_dict['paper_type'] = 'survey'
                    exp_setup = analysis_dict.setdefault('experimental_setup', {})
                    datasets = exp_setup.setdefault('datasets', [])
                    metrics = exp_setup.setdefault('evaluation_metrics', [])
                
                    # Danh sách các "retrieval sources" thường bị nhầm thành datasets
                    FAKE_DATASETS = {
                        'wikipedia', 'factoidwiki', 'dataset-base', 'search engine',
                        'pre-training corpus', 'common crawl', 'c4', 'pile',
                        'arxiv', 'pubmed', 'online database', 'freebase', 'cmekg'
                    }
                    
                    # Kiểm tra xem datasets có bị sai không
                    is_datasets_suspicious = (
                        not datasets 
                        or len(datasets) < 2
                        or any(d.lower().strip() in FAKE_DATASETS for d in datasets)
                    )
                    
                    if is_datasets_suspicious:
                        print(f"  [yellow]🔄 Datasets suspicious/empty. Running Heuristic Correction...[/]")
                        common_rag_benchmarks = [
                            'Natural Questions', 'TriviaQA', 'HotpotQA', 'MS-MARCO', 
                            'SQuAD', 'FEVER', 'MMLU', 'GSM8K', '2WikiMultiHopQA', 'MuSiQue',
                            'Web Questions', 'PopQA', 'ELI5', 'NarrativeQA', 'ASQA',
                            'Qasper', 'COVID-QA', 'QuALITY', 'ARC', 'CommonsenseQA',
                            'Wizard of Wikipedia', 'WikiEvent', 'RAMS', 'T-REx',
                            'HellaSwag', 'StrategyQA', 'PubHealth', 'CodeSearchNet'
                        ]
                        found_ds = [bm for bm in common_rag_benchmarks if bm.lower() in markdown_text.lower()]
                        
                        if found_ds:
                            # Merge với datasets cũ (nếu có) nhưng loại bỏ fake datasets
                            kept_ds = [d for d in datasets if d.lower().strip() not in FAKE_DATASETS]
                            merged = list(dict.fromkeys(kept_ds + found_ds))  # unique, preserve order
                            analysis_dict['experimental_setup']['datasets'] = merged[:10]
                            print(f"  [green]   ✅ Corrected datasets: {merged[:10]}[/]")
                        else:
                            analysis_dict['experimental_setup']['datasets'] = ["Text Corpora", "Structured Knowledge Bases"]

                    # Kiểm tra metrics có đáng ngờ không (Đã đưa vào trong block của Survey)
                    SUSPECT_METRICS = {'cosine similarity', 'similarity score', 'distance'}
                    is_metrics_suspicious = (
                        not metrics
                        or all(m.lower().strip() in SUSPECT_METRICS for m in metrics)
                    )

                    if is_metrics_suspicious:
                        print(f"  [yellow]🔄 Metrics suspicious. Running Heuristic Correction...[/]")
                        common_rag_metrics = [
                            'Exact Match', 'F1', 'BLEU', 'ROUGE', 'ROUGE-L', 'Accuracy', 
                            'Recall', 'Precision', 'Hit Rate', 'MRR', 'NDCG', 
                            'BertScore', 'RAGQuestEval', 'Faithfulness', 'Relevance'
                        ]
                        found_mt = [m for m in common_rag_metrics if m.lower() in markdown_text.lower()]
                        if found_mt:
                            analysis_dict['experimental_setup']['evaluation_metrics'] = found_mt[:10]
                            print(f"  [green]   ✅ Corrected metrics: {found_mt[:10]}[/]")

                analyses.append(analysis_dict)
                print(f"  [green]✅ Phân tích thành công![/]")

                try:
                    save_paper_to_db(analysis_dict)
                except Exception as db_err:
                    print(f"  [yellow]⚠️ Lỗi lưu vào Knowledge Base (không ảnh hưởng pipeline): {db_err}[/]")                    
            else:
                print(f"  [red]❌ Không thể trích xuất JSON hợp lệ.[/]")

        except Exception as e:
            print(f"  [red]❌ Lỗi node khi xử lý file: {str(e)[:100]}...[/]")
            continue

    # === 4. THAY ĐỔI TRẠNG THÁI NẾU PIPELINE BỊ LỖI HOÀN TOÀN ===
    if not analyses:
        return {"analyses": [], "status": "analyze_failed", "error_message": "Không có file paper nào được trích xuất thành công sang JSON."}

    return {"analyses": analyses, "status": "completed"}

def critique_node(state: ResearchState) -> dict:
    """Node đánh giá chất lượng bài Literature Review"""
    print("\n[bold magenta]🧐 [Critic Node] Đang phản biện bài Literature Review...[/bold magenta]")
    
    # Lấy retry count hiện tại
    retry_count = state.get("retry_count", 0)
    
    task = Task(
        description=f"""
        Review the following Literature Review and the original Source JSONs.
        
        [Source JSONs]:
        {json.dumps(state['analyses'], indent=2, ensure_ascii=False)}
        
        [Literature Review]:
        {state['literature_review']}
        
        Evaluate based on:
        1. Citation Accuracy: Do [1], [2] correctly match the papers?
        2. Hallucination Check: Are there claims not supported by the JSONs?
        
        Output ONLY a valid JSON object with this exact structure:
        {{
          "is_valid": true/false,
          "score": 1-10,
          "feedback": "Detailed feedback on what needs to be fixed. If is_valid is true, write 'No issues found'."
        }}
        """,
        expected_output="A JSON object containing the critique.",
        agent=critic_agent,
    )
    
    crew = Crew(agents=[critic_agent], tasks=[task], verbose=False)
    result = crew.kickoff()
    
    # Parse JSON từ output của Agent
    critique_data = {"is_valid": True, "score": 10, "feedback": "No issues found"}
    try:
        raw_text = str(result)
        start = raw_text.find('{')
        end = raw_text.rfind('}') + 1
        if start != -1 and end != -1:
            critique_data = json.loads(raw_text[start:end])
    except Exception as e:
        print(f"[yellow]⚠️ Không parse được JSON từ Critic, mặc định chấp nhận bài viết.[/yellow]")
        
    is_valid = critique_data.get("is_valid", False)
    print(f"[magenta]📊 Critic Score: {critique_data.get('score')}/10 | Valid: {is_valid}[/magenta]")
    
    # === FIX LỖI TRẠNG THÁI DỪNG SỚM ===
    # Xác định trạng thái cuối cùng: Nếu hợp lệ hoặc đã hết lượt sửa -> completed
    if not is_valid and (retry_count + 1) <= MAX_REVISIONS:
        final_status = "needs_revision"
    else:
        final_status = "completed"
    
    return {
        "critique_result": critique_data,
        "retry_count": retry_count + 1,
        "status": final_status
    }

from typing import List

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
        authors_text = ", ".join(authors[:3]) if authors else "N/A"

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
Key Datasets: {datasets_text}
Baselines: {baselines_text}
Evaluation Metrics: {metrics_text}
Key Findings: {key_findings.get('main_results', 'N/A')}
Limitations: {limitations_text}
Relevance Score: {analysis.get('relevance_score', 'N/A')}/10
"""

    return text

from pathlib import Path
import time
from typing import Dict, Any

def synthesize_node(state: ResearchState) -> dict:
    """Node 4: Tổng hợp Literature Review từ các paper đã phân tích
    - Retry khi gặp lỗi tạm thời
    - Fallback sang LLM khác
    - Nếu vẫn fail, trả về review tối thiểu thay vì crash workflow
    """
    from src.utils.llm_config import get_llm

    print(f"\n[bold cyan]📝 [Synthesize Node] Đang viết Literature Review từ {len(state['analyses'])} papers...[/]")

    # ===== Safety check =====
    analyses = state.get("analyses", [])
    topic = state.get("topic", "Unknown Topic")

    if not analyses:
        fallback_review = f"""# Literature Review: {topic}

> ⚠️ Không có phân tích paper nào để tổng hợp.

## Research Gaps
- Chưa có dữ liệu đầu vào nên không thể xác định research gaps.

## Conclusion & Future Directions
- Cần chạy các node trước để thu thập và phân tích paper.
"""
        report_path = Path("data/reports/literature_review.md")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(fallback_review, encoding="utf-8")
        print(f"[bold yellow]⚠️ Không có analyses. Đã lưu fallback review vào: {report_path}[/]")
        return {"literature_review": fallback_review, "status": "fallback"}

    papers_text = format_analyses_for_llm(analyses)

    task_description = f"""
You are provided with the analysis of {len(analyses)} academic papers related to the topic: "{topic}".

{papers_text}

YOUR TASK:
Write a comprehensive, deep, and scholarly Literature Review in Markdown format.

REQUIREMENTS (MUST FOLLOW STRICTLY):
1. **Introduction**: Introduce the topic, the importance of the reviewed papers, and the scope of the review.
2. **Thematic Analysis**: DO NOT just summarize each paper one by one. Group the papers by themes, methodologies, or evolution of the field. Compare and contrast their approaches in at least 2-3 detailed paragraphs.
3. **Comparison Table**: Create a Markdown table comparing the papers (Columns: Paper, Year, Core Method, Key Datasets, Main Results).
4. **Research Gaps**: Identify 3 specific, critical research gaps based on the limitations of these papers. Use bullet points and explain why each gap is important and what is currently missing in the literature.
5. **Conclusion & Future Directions**: Summarize the current state of the art. Provide 3 specific, actionable recommendations for future research based on the identified gaps.
6. **Citations**: Use bracketed numbers [1], [2], [3] to cite the papers corresponding to their order in the input.
7. **References**: Add a References section at the end. CRITICAL: YOU MUST WRITE THE FULL CITATION FOR EACH REFERENCE. DO NOT just write the numbers. 
Format each reference exactly like this example on a separate new line:
[1] Author A, Author B. Title of the Paper. Year.
[2] Author C. Title of Another Paper. Year.

CRITICAL RULE:
- DO NOT hallucinate or invent information. Only use the facts provided in the text above.
- If a paper is a survey, its datasets are the benchmarks it evaluated or discussed.

OUTPUT FORMAT:
Return ONLY the Markdown content of the Literature Review. Do not include any conversational text.
""".strip()

    EXPECTED_OUTPUT = (
        "A comprehensive Literature Review in Markdown format with a comparison table, "
        "detailed research gaps, and actionable future recommendations."
    )

    # ===== Retry / fallback config =====
    llm_configs = [
        {"tier": "creative", "name": "Groq Llama-3.3-70B", "max_retry": 2},
        {"tier": "primary", "name": "Ollama Qwen", "max_retry": 2},
    ]

    retry_error_keywords = (
        "ssl",
        "timeout",
        "connection",
        "502",
        "503",
        "504",
        "apierror",
        "handshake",
        "rate limit",
        "temporarily unavailable",
        "gateway",
    )

    def should_retry(exc: Exception) -> bool:
        text = str(exc).lower()
        return any(k in text for k in retry_error_keywords)

    def save_review(text: str) -> Path:
        report_path = Path("data/reports/literature_review.md")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(text, encoding="utf-8")
        return report_path

    def build_fallback_review() -> str:
        sections = []
        for i, analysis in enumerate(analyses, 1):
            sections.append(f"## Paper {i}\n\n{analysis}")

        return f"""# Literature Review: {topic}

> ⚠️ **Lưu ý**: Quá trình tổng hợp tự động gặp lỗi kết nối hoặc lỗi LLM.
> Bản này là fallback tối thiểu dựa trên {len(analyses)} paper đã phân tích.

## Available Paper Analyses

{chr(10).join(sections)}
"""

    def run_synthesis(llm_tier: str):
        agent = create_synthesizer_agent(llm=get_llm(llm_tier))

        task = Task(
            description=task_description,
            expected_output=EXPECTED_OUTPUT,
            agent=agent,
        )

        crew = Crew(
            agents=[agent],
            tasks=[task],
            verbose=False,
        )

        return crew.kickoff()

    last_error = None

    for cfg in llm_configs:
        llm_tier = cfg["tier"]
        llm_name = cfg["name"]
        max_retry = cfg.get("max_retry", 2)

        for attempt in range(max_retry):
            try:
                if attempt == 0:
                    print(f"[cyan]🤖 Đang dùng {llm_name}...[/]")
                else:
                    wait_time = 2 ** attempt
                    print(f"[yellow]⏳ Retry {attempt + 1}/{max_retry} với {llm_name}, đợi {wait_time}s...[/]")
                    time.sleep(wait_time)

                result = run_synthesis(llm_tier)

                review_text = str(result).strip()
                
                # === ÉP XUỐNG DÒNG & TỰ ĐỘNG BƠM TÊN PAPER NẾU THIẾU ===
                match = re.search(r'(?i)(#{1,3}\s*References\s*\n)', review_text)
                if match:
                    split_idx = match.end()
                    header_text = review_text[:split_idx]
                    refs_text = review_text[split_idx:].strip()
                    
                    # Tìm các dòng reference trong text
                    ref_lines = re.split(r'\n+', refs_text)
                    final_refs = []
                    
                    for line in ref_lines:
                        line = line.strip()
                        if not line or not re.match(r'^\[', line):
                            continue
                            
                        # Lấy số thứ tự [1], [2]...
                        num_match = re.match(r'^(\[\d+\])', line)
                        if num_match:
                            num_str = num_match.group(1)
                            idx_num = int(re.search(r'\d+', num_str).group())
                            
                            # Nếu LLM chỉ ghi mỗi [1] hoặc [1] ... quá ngắn (< 15 ký tự)
                            if len(line) < 15:
                                if idx_num <= len(analyses):
                                    a = analyses[idx_num - 1]
                                    m = a.get('metadata', {})
                                    authors = ", ".join(m.get('authors', ['N/A'])[:3])
                                    title = m.get('title', 'N/A')
                                    year = m.get('year', 'N/A')
                                    line = f"{num_str} {authors}. {title}. {year}."
                                    
                        final_refs.append(line)
                    
                    # Ghép lại với xuống dòng
                    refs_text = "\n\n".join(final_refs)
                    review_text = header_text + refs_text + "\n"
                
                report_path = save_review(review_text)
                
                print(f"[bold green]💾 Đã lưu Literature Review vào: {report_path}[/]")

                return {
                    "literature_review": review_text,
                    "status": "completed",
                }

            except Exception as e:
                last_error = e
                err_text = str(e).lower()
                print(f"[yellow]⚠️ Lỗi với {llm_name} (lần {attempt + 1}/{max_retry}): {str(e)[:200]}[/]")

                if should_retry(e) and attempt < max_retry - 1:
                    continue

                break

    print(f"[red]❌ Không thể synthesize sau khi thử tất cả LLM.[/]")
    print(f"[red]   Lỗi cuối: {str(last_error)[:200]}[/]")

    fallback_review = build_fallback_review()
    report_path = save_review(fallback_review)
    print(f"[yellow]💾 Đã lưu fallback review vào: {report_path}[/]")

    return {
        "literature_review": fallback_review,
        "status": "fallback",
        "error": str(last_error) if last_error else None,
    }