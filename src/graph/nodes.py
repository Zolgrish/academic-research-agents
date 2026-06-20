# src/graph/nodes.py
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
from src.agents.analyzer_agent import analyzer_agent
from src.tools.pdf_parser_tool import download_pdf_tool, parse_pdf_tool
from src.models.paper_analysis import PaperAnalysis
from src.tools.paper_reader_tool import extract_metadata

# ==========================================
# HELPER FUNCTIONS (Tối ưu hệ thống)
# ==========================================
def release_ollama_vram():
    """Giải phóng VRAM của Ollama"""
    try:
        httpx.post("http://localhost:11434/api/generate", json={
            "model": "qwen3.5:9b",
            "keep_alive": 0,  # Giải phóng ngay lập tức
            "prompt": ""
        }, timeout=10)
        print("[yellow]🧹 Đã giải phóng VRAM của Ollama[/]")
        time.sleep(2)  # Đợi 2 giây để VRAM được giải phóng hoàn toàn
    except Exception as e:
        print(f"[red]⚠️ Không thể giải phóng VRAM: {e}[/]")

def _extract_json_from_text(text: str):
    """Cố gắng lấy dict JSON từ raw text của LLM."""
    if not text:
        return None

    text = text.strip()

    # 1) Thử lấy block JSON lớn nhất
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None

    json_str = m.group(0)

    # 2) Parse trực tiếp
    try:
        return json.loads(json_str)
    except Exception:
        pass

    # 3) Sửa vài lỗi nhẹ thường gặp
    fixed = json_str
    fixed = fixed.replace("```json", "").replace("```", "")
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)  # bỏ trailing comma

    try:
        return json.loads(fixed)
    except Exception:
        return None
    
def _sanitize_analysis(parsed_json: dict, md_path: str) -> dict:
    """Sửa các lỗi validation phổ biến trước khi pass qua PaperAnalysis."""
    import re as _re
    
    metadata = parsed_json.get('metadata', {}) or {}
    
    # === Fix title: đảm bảo là string, không phải null/list ===
    title = metadata.get('title')
    if not isinstance(title, str):
        if isinstance(title, list):
            title = ' '.join(str(t) for t in title if t)
        elif title is None:
            title = ''
        else:
            title = str(title)
    metadata['title'] = title.strip() or os.path.basename(md_path).replace('.md', '')
    
    # === Fix authors: đảm bảo là list string ===
    authors = metadata.get('authors', [])
    if not isinstance(authors, list):
        authors = [str(authors)] if authors else []
    else:
        authors = [str(a) for a in authors if a]
    if not authors:
        authors = ['Unknown Author']
    metadata['authors'] = authors
    
    # === Fix year: đảm bảo là int ===
    year = metadata.get('year')
    if not isinstance(year, int) or year < 1900 or year > 2100:
        # Lấy từ filename: 2312.10997 -> 2023
        fn_match = _re.search(r'^(\d{2})\d{2}\.', os.path.basename(md_path))
        year = 2000 + int(fn_match.group(1)) if fn_match else 2024
    metadata['year'] = year
    
    # === Fix venue: đảm bảo là string ===
    venue = metadata.get('venue')
    if not isinstance(venue, str) or not venue:
        metadata['venue'] = 'arXiv'
    
    parsed_json['metadata'] = metadata
    
    # === Fix citation_key: regenerate nếu không match pattern ===
    ck = parsed_json.get('citation_key', '')
    ck_pattern = r'^[a-zA-Z]+\d{4}[a-zA-Z0-9]*$'
    if not isinstance(ck, str) or not _re.match(ck_pattern, ck):
        # Regenerate từ first author + year
        first_author = authors[0] if authors else 'paper'
        # Lấy last name, remove non-alpha
        last_name = _re.sub(r'[^a-zA-Z]', '', first_author.split()[-1] if ' ' in first_author else first_author).lower()
        if not last_name:
            last_name = 'paper'
        parsed_json['citation_key'] = f"{last_name}{year}"
    
    # === Fix scores: đảm bảo trong range 1-10 ===
    for score_field in ['relevance_score', 'novelty_score']:
        val = parsed_json.get(score_field)
        if not isinstance(val, int) or val < 1 or val > 10:
            parsed_json[score_field] = 5
    
    # === Fix paper_type ===
    if parsed_json.get('paper_type') not in ['research', 'survey']:
        title_lower = (metadata.get('title') or '').lower()
        parsed_json['paper_type'] = 'survey' if any(
            k in title_lower for k in ['survey', 'review', 'overview', 'taxonomy']
        ) else 'research'
    
    # === Fix one_sentence_summary: đảm bảo là string ===
    oss = parsed_json.get('one_sentence_summary')
    if not isinstance(oss, str):
        parsed_json['one_sentence_summary'] = str(oss or '')[:300]
    
    return parsed_json

def _force_coerce_to_schema(parsed_json: dict, md_path: str) -> dict:
    """Ép buộc coerce mọi field để pass schema."""
    parsed_json = _sanitize_analysis(parsed_json, md_path)
    
    # Đảm bảo các sub-objects tồn tại
    defaults = {
        'research_problem': {'problem_statement': 'N/A', 'motivation': 'N/A'},
        'methodology': {'core_method': 'N/A', 'key_components': [], 'technical_details': 'N/A'},
        'experimental_setup': {'datasets': [], 'baselines': [], 'evaluation_metrics': []},
        'key_findings': {'main_results': 'N/A', 'conclusions': 'N/A'},
        'critical_analysis': {'strengths': [], 'limitations': [], 'potential_applications': []},
    }
    for key, default in defaults.items():
        if not isinstance(parsed_json.get(key), dict):
            parsed_json[key] = default
        else:
            # Đảm bảo các field required tồn tại
            for k, v in default.items():
                if k not in parsed_json[key] or parsed_json[key][k] is None:
                    parsed_json[key][k] = v
    
    PaperAnalysis.model_validate(parsed_json)
    return parsed_json

def extract_arxiv_papers(text: str) -> List[dict]:
    """🧠 Quét text output của Agent để tìm các ID arXiv và chuẩn hóa thành URL PDF"""
    # Regex tìm ID arxiv (ví dụ: 2005.11401) từ URL abs hoặc pdf
    ids = re.findall(r"arxiv\.org/(?:abs|pdf)/([\d\.]+)", text)
    papers = []
    seen = set()
    for arxiv_id in ids:
        if arxiv_id not in seen:
            seen.add(arxiv_id)
            papers.append({
                "title": f"ArXiv Paper {arxiv_id}",
                "url": f"https://arxiv.org/pdf/{arxiv_id}.pdf", # Luôn lấy link PDF để tải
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
    
    # 🧠 Smart Extract: Không cần Agent trả về JSON, cứ có URL arxiv là bắt được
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
    
    # 🔥 TỐI ƯU VRAM: Đuổi Ollama ra khỏi VRAM trước khi gọi Marker
    release_ollama_vram()
    
    parsed_paths = []
    for paper in state['search_results']:
        url = paper['url']
        print(f"  ⬇️ Đang xử lý: {paper.get('arxiv_id', url)}")
        
        try:
            # 1. Download
            pdf_path = download_pdf_tool.run(url=url)
            if "Error" in str(pdf_path) or not os.path.exists(str(pdf_path)):
                print(f"  [red]❌ Lỗi download: {pdf_path}[/]")
                continue # 🛡️ Skip paper này, không crash pipeline
                
            # 2. Parse
            md_path = parse_pdf_tool.run(pdf_path=str(pdf_path))
            if "Error" in str(md_path) or not os.path.exists(str(md_path)):
                print(f"  [red]❌ Lỗi parse: {md_path}[/]")
                continue # 🛡️ Skip paper này
                
            parsed_paths.append(str(md_path))
            print(f"  [green]✅ Đã lưu Markdown: {os.path.basename(md_path)}[/]")
        except Exception as e:
            print(f"  [red]❌ Exception khi xử lý {url}: {e}[/]")
            continue # 🛡️ Bắt lỗi unexpected, vẫn tiếp tục loop
            
    if not parsed_paths:
        return {"markdown_paths": [], "status": "parse_failed", "error_message": "No papers parsed successfully"}
        
    return {"markdown_paths": parsed_paths, "status": "parsed"}

def analyze_with_retry(md_path: str, max_retries: int = 3):
    """Phân tích paper với retry + fallback JSON rescue + backup LLM."""
    from src.agents.analyzer_agent import create_analyzer_agent
    from src.utils.llm_config import get_llm
    
    retryable_markers = (
        "timeout", "timed out", "invalid response",
        "none or empty", "apiconnectionerror",
        "connection timed out", "ollamaexception",
    )
    
    # Thử với primary LLM trước, sau đó fallback sang backup
    use_backup = False
    
    for attempt in range(max_retries):
        try:
            if attempt > 0:
                wait_time = 5 + attempt * 3
                print(f"[yellow]⏳ Retry lần {attempt+1}/{max_retries}, đợi {wait_time}s...[/]")
                time.sleep(wait_time)
                
                # Sau 2 lần fail với primary, chuyển sang backup LLM (Groq)
                if attempt >= 2 and not use_backup:
                    print("[yellow] Chuyển sang dùng backup LLM (Groq)...[/]")
                    use_backup = True

            # Tạo agent động với LLM tương ứng
            llm_tier = "backup" if use_backup else "primary"
            agent = create_analyzer_agent()  # Cần sửa create_analyzer_agent để nhận llm
            
            task = Task(
                description=f"""
Analyze the academic paper at: {md_path}

Use ONLY the 'Read Paper Sections' tool.

CRITICAL RULES:
1. Output ONLY a valid raw JSON object.
2. NO markdown blocks. NO explanations.
3. citation_key MUST match pattern: ^[a-zA-Z]+\\d{{4}}[a-zA-Z0-9]*$ (e.g. "lewis2020rag")
4. metadata.title MUST be a string (not null, not list).
5. If information is unavailable, use null or [].
6. paper_type is either 'research' or 'survey'.
""",
                expected_output="A raw, valid JSON object matching the PaperAnalysis schema.",
                agent=agent,
                output_pydantic=PaperAnalysis,
            )

            crew = Crew(agents=[agent], tasks=[task], verbose=False)
            result = crew.kickoff()

            if result is None:
                raise ValueError("Invalid response from LLM call - None or empty.")

            if hasattr(result, "pydantic") and result.pydantic:
                parsed = result.pydantic.model_dump()
                return parsed

            # Cách 2: raw text -> parse JSON
            raw_text = ""
            if hasattr(result, "raw") and result.raw:
                raw_text = result.raw
            elif hasattr(result, "text") and result.text:
                raw_text = result.text
            else:
                raw_text = str(result)

            parsed_json = _extract_json_from_text(raw_text)
            if parsed_json and isinstance(parsed_json, dict):
                # Sanitize trước khi validate
                parsed_json = _sanitize_analysis(parsed_json, md_path)
                try:
                    PaperAnalysis.model_validate(parsed_json)
                    return parsed_json
                except Exception as schema_err:
                    print(f"[yellow]⚠️ JSON parse được nhưng chưa pass schema: {str(schema_err)[:200]}[/]")
                    # Thử fix nặng hơn: coerce tất cả fields
                    try:
                        return _force_coerce_to_schema(parsed_json, md_path)
                    except Exception:
                        pass

            raise ValueError("Invalid response from LLM call - None or empty.")

        except Exception as e:
            err_text = str(e).lower()
            if attempt < max_retries - 1 and any(marker in err_text for marker in retryable_markers):
                print(f"[yellow]⚠️ Lỗi tạm thời: {str(e)[:120]}[/]")
                release_ollama_vram()
                continue
            raise

def analyze_node(state: ResearchState) -> dict:
    """Node 3: Phân tích Markdown thành JSON"""
    print(f"\n[bold cyan]🧠 [Analyze Node] Đang phân tích {len(state['markdown_paths'])} file...[/]\n")
    
    analyses = []
    for i, md_path in enumerate(state['markdown_paths']):
        print(f"  🔬 [{i+1}/{len(state['markdown_paths'])}] Đang phân tích: {os.path.basename(md_path)}")
        
        if i > 0:
            print("[yellow]⏳ Đợi GPU ổn định...[/]")
            time.sleep(2)
        
        try:
            analysis_dict = analyze_with_retry(md_path, max_retries=3)

            if analysis_dict:
                markdown_text = Path(md_path).read_text(encoding='utf-8')
                original_meta = extract_metadata(markdown_text, filename=os.path.basename(md_path))
                
                agent_title = analysis_dict.get('metadata', {}).get('title', '')
                orig_title = original_meta['title']
                if orig_title and (
                    not agent_title
                    or re.fullmatch(r'\{\d+\}-+', agent_title.strip())
                    or len(set(agent_title.lower().split()) & set(orig_title.lower().split())) / max(len(agent_title.split()), len(orig_title.split()), 1) < 0.5
                ):
                    print(f"  [yellow]⚠️ Title hallucination detected! Using original title.[/]")
                    analysis_dict['metadata']['title'] = orig_title
                
                agent_year = analysis_dict.get('metadata', {}).get('year')
                orig_year = original_meta['year']
                if agent_year and orig_year and abs(agent_year - orig_year) > 2:
                    print(f"  [yellow]⚠️ Year mismatch! Agent={agent_year}, Original={orig_year}. Using original.[/]")
                    analysis_dict['metadata']['year'] = orig_year

                analyses.append(analysis_dict)
                print(f"  [green]✅ Phân tích thành công![/]")
            else:
                print(f"  [red]❌ Không thể trích xuất JSON hợp lệ.[/]")
                
        except Exception as e:
            print(f"  [red]❌ Lỗi node: {str(e)[:100]}...[/]")
            continue
    
    return {"analyses": analyses, "status": "completed"}

def verify_metadata(analysis: dict, markdown_path: str) -> dict:
    """
    Verify metadata từ Agent với file gốc
    Nếu title quá khác biệt, dùng title từ file gốc
    """
    from pathlib import Path
    from src.tools.paper_reader_tool import extract_metadata
    
    # Đọc file gốc
    markdown = Path(markdown_path).read_text(encoding='utf-8')
    original_metadata = extract_metadata(markdown)
    
    # Verify title
    agent_title = analysis.get('metadata', {}).get('title', '')
    original_title = original_metadata['title']
    
    # Nếu title khác biệt quá nhiều (>50% khác nhau), dùng title gốc
    if agent_title and original_title:
        # Tính độ tương đồng đơn giản (số từ chung)
        agent_words = set(agent_title.lower().split())
        original_words = set(original_title.lower().split())
        similarity = len(agent_words & original_words) / max(len(agent_words), len(original_words))
        
        if similarity < 0.5:  # Khác biệt quá nhiều
            print(f"  [yellow]⚠️ Title hallucination detected![/]")
            print(f"     Agent: {agent_title}")
            print(f"     Original: {original_title}")
            print(f"     Using original title...")
            analysis['metadata']['title'] = original_title
    
    # Verify year
    agent_year = analysis.get('metadata', {}).get('year')
    original_year = original_metadata['year']
    if agent_year != original_year:
        print(f"  [yellow]⚠️ Year mismatch: Agent={agent_year}, Original={original_year}[/]")
        analysis['metadata']['year'] = original_year
    
    return analysis