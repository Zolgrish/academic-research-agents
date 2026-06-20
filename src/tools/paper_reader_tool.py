import re
import os
from pathlib import Path
from crewai.tools import tool
from rich import print

def clean_text_for_llm(text: str) -> str:
    """Làm sạch text để giảm nhiễu trước khi đưa vào LLM."""
    text = re.sub(r'\$\$.*?\$\$', '[MATH_EQUATION]', text, flags=re.DOTALL)
    text = re.sub(r'\\\[.*?\\\]', '[MATH_EQUATION]', text, flags=re.DOTALL)
    text = re.sub(r'\$[^$]+\$', '[MATH]', text)
    text = re.sub(r'\\\(.*?\\\)', '[MATH]', text, flags=re.DOTALL)
    text = text.replace('{', '(').replace('}', ')')
    text = re.sub(r'\[\d+(?:[,\s\-]*\d+)*\]', '', text)
    text = re.sub(r'\[#page-\d+-\d+\]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def _strip_markup(text: str) -> str:
    """Loại bỏ markup nhẹ để phục vụ nhận diện title/heading."""
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('**', '').replace('__', '').replace('*', '')
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def _normalize_heading(text: str) -> str:
    """Chuẩn hóa heading để match linh hoạt hơn."""
    text = _strip_markup(text)
    text = re.sub(r'^\s*(#{1,6})\s*', '', text)
    text = re.sub(r'^\s*(?:\d+|[IVXLC]+)\.?\s*', '', text, flags=re.IGNORECASE)
    return text.strip()

def _extract_raw_headings(lines: list) -> list:
    """Trích xuất heading gốc từ markdown để giữ lại context."""
    headings = []
    for i, line in enumerate(lines):
        m = re.match(r'^\s*(#{1,6})\s+(.+?)\s*$', line)
        if m:
            headings.append((i, m.group(2).strip()))
            continue
        
        # Bắt heading kiểu "3.1. Related Work" hoặc "A. Methodology" hoặc "II. OVERVIEW"
        m2 = re.match(r'^\s*(?:[IVXLC]+|\d+(?:\.\d+)*|[A-Z])\.?\s+([A-Z][A-Za-z0-9,\-–—:/() ]{4,120})\s*$', line)
        if m2:
            headings.append((i, m2.group(1).strip()))
            continue
    return headings

def extract_metadata(markdown: str, filename: str = "") -> dict:
    """Trích xuất metadata cơ bản từ markdown, bỏ qua page separators và rác đầu file."""
    lines = markdown.splitlines()
    header_text = "\n".join(lines[:60])

    def looks_like_title(line: str) -> bool:
        t = _strip_markup(re.sub(r'^\s*#*\s*', '', line)).strip()
        if not t:
            return False

        lower = t.lower()

        # Loại bỏ image-only markdown như ![](_page_0_Picture_1.jpeg)
        if re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', t):
            return False
        # Loại bỏ dòng chỉ còn lại image sau khi strip markup
        stripped_of_images = re.sub(r'!\[[^\]]*\]\([^)]+\)', '', t).strip()
        if not stripped_of_images or len(re.findall(r'[A-Za-z][A-Za-z\-]+', stripped_of_images)) < 3:
            return False

        if any(k in lower for k in [
            'abstract', 'introduction', 'references', 'index terms', 'keywords'
        ]):
            return False

        if re.fullmatch(r'\{\d+\}-+', t):
            return False

        if re.fullmatch(r'[-–—\s]+', t):
            return False

        if t.startswith('<span') or '@' in t:
            return False

        words = re.findall(r'[A-Za-z][A-Za-z\-]+', t)
        if len(words) < 3:
            return False

        if len(t) < 20:
            return False

        return True

    title = ""
    title_idx = None

    # Tìm title trong 40 dòng đầu
    for i, line in enumerate(lines[:40]):
        candidate = _strip_markup(re.sub(r'^\s*#*\s*', '', line)).strip()
        if not candidate:
            continue

        # Bỏ qua image-only markdown
        if re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', candidate):
            continue
        # Bỏ qua separator / rác đầu file
        if re.fullmatch(r'\{\d+\}-+', candidate):
            continue
        if candidate.startswith('{') or candidate.startswith('<span') or '@' in candidate:
            continue
        if looks_like_title(line):
            title = candidate
            title_idx = i
            break

    # Fallback sâu hơn: nếu vẫn không có title, tìm đoạn text dài đầu tiên hợp lệ
    if not title:
        for i, line in enumerate(lines[:80]):
            candidate = _strip_markup(re.sub(r'^\s*#*\s*', '', line)).strip()
            if (candidate
                and not re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', candidate)
                and not re.fullmatch(r'\{\d+\}-+', candidate)
                and not candidate.startswith('{')
                and not candidate.startswith('<span')
                and '@' not in candidate
                and len(candidate) >= 25
                and len(re.findall(r'[A-Za-z][A-Za-z\-]+', candidate)) >= 4):
                title = candidate
                title_idx = i
                break

    # Year
    year = 2024
    if filename:
        filename_match = re.search(r'^(\d{2})\d{2}', os.path.basename(filename))
        if filename_match:
            year = 2000 + int(filename_match.group(1))

    if year == 2024 and not filename:
        arxiv_match = re.search(r'(?:arXiv|arxiv)[\s:]*(\d{2})\d{2}\.\d+', header_text, re.IGNORECASE)
        if arxiv_match:
            year = 2000 + int(arxiv_match.group(1))

    # Authors
    authors = []
    start = title_idx + 1 if title_idx is not None else 0
    end = min(start + 15, len(lines))
    scored = []

    for line in lines[start:end]:
        raw = _strip_markup(line)
        lower = raw.lower()

        if not raw or any(k in lower for k in ['abstract', 'keywords', 'index terms', 'introduction']):
            continue
        if '@' in raw or any(k in lower for k in ['university', 'institute', 'department', 'school', 'lab']):
            continue

        names = re.findall(r'[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+', raw)
        if names:
            score = len(names) * 10 + raw.count(',') + raw.count(' and ')
            scored.append((score, names, raw))

    if scored:
        scored.sort(reverse=True)
        authors = scored[0][1][:5]

    return {
        "title": title,
        "authors": authors,
        "year": year,
        "venue": "arXiv",
    }


def _bucket_for_heading(title: str) -> str:
    """Map heading sang bucket section chuẩn chung cho mọi loại paper."""
    t = _normalize_heading(title).lower()

    if 'abstract' in t:
        return 'abstract'
    if 'introduction' in t:
        return 'introduction'
    
    # Background / Related Work
    if any(k in t for k in ['related work', 'background', 'preliminaries', 'overview', 'literature review']):
        return 'background'
    
    # Methodology / Architecture / Approach (Cả research và survey)
    if any(k in t for k in ['method', 'methodology', 'approach', 'framework', 'models', 'architecture', 'taxonomy', 'algorithm', 'design', 'formulation', 'implementation']):
        return 'methods'
    
    # Experiments / Setup / Datasets
    if any(k in t for k in ['experiment', 'experimental setup', 'setup', 'materials', 'implementation details', 'training', 'benchmark']):
        return 'experiments'
    
    # Results / Evaluation / Applications
    if any(k in t for k in ['results', 'findings', 'evaluation', 'performance', 'applications', 'ablation', 'comparison', 'analysis']):
        return 'results'
    
    # Discussion / Challenges / Limitations
    if any(k in t for k in ['discussion', 'future', 'challenges', 'prospects', 'limitations', 'open issues', 'threats to validity']):
        return 'discussion'
    
    if 'conclusion' in t or 'summary' in t:
        return 'conclusion'
    
    return None

def extract_sections(markdown: str) -> dict:
    """
    Trích xuất raw sections (không bucket hóa) để đưa vào hàm xử lý thông minh.
    """
    text = markdown.replace('\r\n', '\n')
    lines = text.split('\n')
    headings = _extract_raw_headings(lines)

    if not headings:
        return {}

    sections = {}
    for idx, (start_line, title) in enumerate(headings):
        if idx == 0 and start_line < 15: # Bỏ qua title paper ở đầu
            continue

        end_line = headings[idx + 1][0] if idx + 1 < len(headings) else len(lines)
        content = "\n".join(lines[start_line + 1:end_line]).strip()
        
        # Dọn markup rác
        content = re.sub(r'\{\d+\}-+', '', content)
        content = re.sub(r'<span[^>]*></span>', '', content)
        content = re.sub(r'!?\[[^\]]*\]\([^)]+\)', '', content)

        if content:
            sections[title] = content

    return sections


def fallback_chunking(text: str, n_chunks: int = 4, chunk_size: int = 2000) -> dict:
    """Fallback khi không tách được section theo heading."""
    ref_match = re.search(r'(?im)^\s*#*\s*References\s*$', text)
    if ref_match:
        text = text[:ref_match.start()]

    total_len = len(text)
    if total_len <= chunk_size:
        return {"part_1": text.strip()}

    step = max(1, total_len // n_chunks)
    chunks = {}
    for i in range(n_chunks):
        start = i * step
        end = total_len if i == n_chunks - 1 else min(total_len, (i + 1) * step)
        chunk = text[start:end].strip()[:chunk_size]
        if chunk:
            chunks[f"part_{i+1}"] = chunk
    return chunks

def process_paper_sections(raw_sections: dict, metadata: dict, paper_type: str, markdown: str) -> dict:
    """
    Universal Academic Paper Parser.
    Giữ nguyên cấu trúc chuẩn (STEM), nhưng tôn trọng cấu trúc đặc thù (Humanities/Social Sciences).
    """
    # 1. SECTION ALIASES
    SECTION_ALIASES = {
        "abstract": "abstract", "summary": "abstract",
        "introduction": "introduction", "intro": "introduction",
        "conclusion": "conclusion", "conclusions": "conclusion", "closing_remarks": "conclusion",
        "background": "background", "related_work": "background", "literature_review": "background",
        "preliminaries": "background", "motivation": "background",
        "method": "methods", "methods": "methods", "methodology": "methods",
        "approach": "methods", "framework": "methods", "taxonomy": "methods",
        "architecture": "methods", "algorithm": "methods", "design": "methods", 
        "implementation": "methods", "retrieval": "methods", "generation": "methods",
        "results": "results", "evaluation": "results", "findings": "results",
        "performance": "results", "ablation": "results", "comparison": "results",
        "experiments": "experiments", "experimental_setup": "experiments", 
        "setup": "experiments", "materials": "experiments", "training": "experiments", "benchmark": "experiments",
        "discussion": "discussion", "limitations": "discussion", "future_work": "discussion",
        "challenges": "discussion", "future_directions": "discussion", "open_issues": "discussion",
    }

    # 2. NORMALIZE & MERGE
    normalized_sections = {}
    custom_sections = {}

    for key, content in raw_sections.items():
        if not content:
            continue

        key_norm = key.strip().lower()
        # Regex mạnh hơn: bắt "3.1. ", "3.1 ", "A. ", "IV. "
        key_norm = re.sub(r'^(\d+(\.\d+)*\s*|[\divx]+\.\s*|[a-z]\.\s*)', '', key_norm)
        key_norm = re.sub(r'[\s\-]+', '_', key_norm)
        key_norm = re.sub(r'[^a-z_]', '', key_norm)

        canonical = SECTION_ALIASES.get(key_norm)

        if canonical:
            if canonical not in normalized_sections:
                normalized_sections[canonical] = content
            else:
                normalized_sections[canonical] += "\n\n" + content
        else:
            if key_norm not in custom_sections:
                custom_sections[key_norm] = content
            else:
                custom_sections[key_norm] += "\n\n" + content

    # 3. SMART BUDGET ALLOCATION
    total_paper_len = len(markdown) if markdown else 10000
    
    budgets = {
        "abstract": 800, "introduction": 1000, "background": 1000,
        "methods": 1500, "experiments": 1000, "results": 1000,
        "discussion": 800, "conclusion": 800,
    }

    if paper_type == "survey":
        budgets.update({
            "background": 1200, "methods": 2000,      
            "experiments": 500, "discussion": 1200,   
        })

    custom_budget = min(1500, max(800, total_paper_len // 10))
    for custom_key in custom_sections.keys():
        budgets[custom_key] = custom_budget

    # 4. EXTRACT & TRUNCATE
    def process(text, budget):
        if not text: return ""
        truncated = text[:budget]
        if len(text) > budget:
            cut = max(truncated.rfind("."), truncated.rfind("?"), truncated.rfind("!"))
            if cut > budget * 0.6:
                truncated = truncated[:cut + 1]
        return clean_text_for_llm(truncated)

    final_sections = {}
    total_extracted = 0

    standard_order = [
        "abstract", "introduction", "background", "methods", 
        "experiments", "results", "discussion", "conclusion"
    ]

    for sec in standard_order:
        if sec in normalized_sections:
            txt = process(normalized_sections[sec], budgets.get(sec, 800))
            if len(txt) > 50:
                final_sections[sec] = txt
                total_extracted += len(txt)

    for sec, content in custom_sections.items():
        txt = process(content, budgets.get(sec, 800))
        if len(txt) > 80:
            final_sections[sec] = txt
            total_extracted += len(txt)

    # 5. ULTIMATE FALLBACK
    if len(final_sections) < 2:
        all_content = "\n\n".join(raw_sections.values())
        txt = process(all_content, 4000)
        if len(txt) > 100:
            final_sections = {"main_content": txt}
            total_extracted = len(txt)

    return {
        "metadata": metadata,
        "paper_type": paper_type,
        "sections": final_sections,
        "full_length": len(markdown),
        "extracted_length": total_extracted,
        "compression_ratio": f"{(total_extracted / len(markdown) * 100):.1f}%" if markdown else "0.0%",
    }

@tool("Read Paper Sections")
def read_paper_sections(markdown_path: str) -> dict:
    """
    Đọc và trích xuất các section từ paper.
    Tự động nhận diện cấu trúc chuẩn và giữ lại các section đặc thù của lĩnh vực.
    """
    path = Path(markdown_path)
    if not path.exists():
        return {"error": f"File not found: {markdown_path}"}

    try:
        markdown = path.read_text(encoding="utf-8")
    except Exception as e:
        return {"error": str(e)}

    print(f"[cyan]📖 Reading paper: {path.name} ({len(markdown)} chars)[/cyan]")
    metadata = extract_metadata(markdown, filename=path.name)
    print(f"[green]  Title: {metadata['title'][:60]}...[/green]")

    raw_sections = extract_sections(markdown)

    title_lower = (metadata.get("title") or "").lower()
    paper_type = "survey" if any(k in title_lower for k in ["survey", "review", "overview", "taxonomy"]) else "research"

    if not raw_sections:
        print(f"[yellow]  ⚠ Không tách được section theo heading. Dùng fallback nhẹ hơn...[/yellow]")
        if paper_type == "survey":
            raw_sections = fallback_chunking(markdown, n_chunks=3, chunk_size=1800)
        else:
            raw_sections = fallback_chunking(markdown, n_chunks=4, chunk_size=2200)

    # Gọi hàm xử lý universal của bạn
    return process_paper_sections(raw_sections, metadata, paper_type, markdown)


@tool("Get Paper Full Text")
def get_paper_full_text(markdown_path: str, max_chars: int = 5000) -> str:
    """Đọc toàn bộ markdown của paper, làm sạch và cắt ngắn nếu quá dài."""
    path = Path(markdown_path)
    if not path.exists():
        return f"Error: File not found: {markdown_path}"

    try:
        text = path.read_text(encoding='utf-8')
        text = clean_text_for_llm(text)
        if len(text) > max_chars:
            text = text[:max_chars] + "\n\n[... TRUNCATED ...]"
        return text
    except Exception as e:
        return f"Error reading file: {e}"