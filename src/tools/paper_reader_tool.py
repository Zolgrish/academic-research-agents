import re
import os
from pathlib import Path
from crewai.tools import tool
from rich import print

def clean_text_for_llm(text: str, paper_type: str = "research") -> str:
    """Làm sạch text để giảm nhiễu nhưng giữ lại bảng quan trọng dưới dạng nén cho LLM."""
    lines = text.split('\n')
    filtered_lines = []
    
    for line in lines:
        stripped = line.strip()
        
        # 1. ƯU TIÊN KIỂM TRA: Phát hiện dòng separator của bảng (|---|---|) trước
        # Cập nhật regex để bắt chính xác cả các ký tự phân tách bên trong
        if re.match(r'^\s*\|[\s\-:|]+\|$', stripped):
            # Khuyên khích giữ lại dòng này để LLM nhận biết đây là một cấu trúc BẢNG
            filtered_lines.append(stripped)
            continue
            
        # 2. KIỂM TRA SAU: Phát hiện dòng dữ liệu của bảng markdown (| col1 | col2 |)
        if stripped.startswith('|') and '|' in stripped[1:]:
            # Nén khoảng trắng thừa giữa các ký tự | để tiết kiệm token tối đa
            # Ví dụ: "|  Natural Questions   |  44.5  |" -> "|Natural Questions|44.5|"
            compressed_line = "|".join([cell.strip() for cell in stripped.split("|")])
            filtered_lines.append(compressed_line)
            continue
            
        # 3. Các dòng văn bản bình thường
        filtered_lines.append(line)
        
    text = '\n'.join(filtered_lines)
    
    # Gom các dòng trống liên tiếp thành tối đa 1 hoặc 2 dòng trống
    text = re.sub(r'\n\s*\n+', '\n\n', text)
    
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
    # Số La Mã/chữ cái phải có dấu chấm, nếu không "Introduction" sẽ mất chữ I
    text = re.sub(r'^\s*(?:\d+(?:\.\d+)*\.?|(?:[IVXLC]+|[A-Z])\.)\s*', '', text, flags=re.IGNORECASE)
    return text.strip()

def _extract_raw_headings(lines: list) -> list:
    """Trích xuất heading gốc từ markdown để giữ lại context."""
    headings = []
    for i, line in enumerate(lines):
        m = re.match(r'^\s*(#{1,6})\s+(.+?)\s*$', line)
        if m:
            headings.append((i, m.group(2).strip()))
            continue
        
        m2 = re.match(r'^\s*(?:[IVXLC]+|\d+(?:\.\d+)*|[A-Z])\.?\s+([A-Z][A-Za-z0-9,\-–—:/() ]{4,120})\s*$', line)
        if m2:
            headings.append((i, m2.group(1).strip()))
            continue
    return headings

# ==========================================
# PRECOMPILED REGEXES (Tối ưu performance)
# ==========================================
PARTICLES = r"(?:van|der|de|la|von|di|den|da|du|le|el)"
NAME_RE = re.compile(
    rf"\b(?:[A-Z][a-z']+|[A-Z]\.?|{PARTICLES})"
    rf"(?:\s+(?:[A-Z][a-z']+|[A-Z]\.?|{PARTICLES}))*"
    rf"\s+[A-Z][a-z']+\b"
)
FILE_YEAR_RE = re.compile(r'^(\d{2})\d{2}')
ARXIV_YEAR_RE = re.compile(r'(?:arXiv|arxiv)[\s:]*(\d{2})\d{2}\.\d+', re.I)
GEN_YEAR_RE = re.compile(r'\b(199\d|20[0-2]\d)\b')
TITLE_WORDS_RE = re.compile(r'[a-z]+')
PREPRINT_NOTICES_RE = re.compile(
    r'^This is a preprint under review at .*?\. Do not redistribute the final version without permission\.\s*'
    r'|^arXiv:\d{4}\.\d+.*',
    flags=re.IGNORECASE
)
MARKUP_RE = re.compile(r'[*_`#]')
HASH_PREFIX_RE = re.compile(r'^\s*#*\s*')
IMG_RE = re.compile(r'!\[[^\]]*\]\([^)]+\)')
WORD_COUNT_RE = re.compile(r'[A-Za-z][A-Za-z\-]+')
SUP_SUB_RE = re.compile(r'</?sup>|</?sub>')
PAREN_RE = re.compile(r'\([^)]*\)')
EMAIL_RE = re.compile(r'[\w\.-]+@[\w\.-]+')
CLEAN_CHARS_RE = re.compile(r'[^a-zA-Z\.\-,;\s\']') # Giữ lại dấu nháy đơn cho O'Neil

def extract_metadata(markdown: str, filename: str = "") -> dict:
    """
    Trích xuất metadata cơ bản từ markdown.
    Mục tiêu:
    - Tìm title tương đối ổn định ở đầu file
    - Trích xuất author ít nhầm hơn
    - Suy luận year từ filename / arXiv / header
    """

    def clean_preprint_notices(text: str) -> str:
        # Loại một số mẫu preprint/arXiv thường gặp ở đầu bài
        text = re.sub(
            r'^This is a preprint under review at .*?\. Do not redistribute the final version without permission\.\s*',
            '',
            text,
            flags=re.IGNORECASE
        )
        text = re.sub(
            r'^arXiv:\d{4}\.\d+(?:\s+\[[^\]]+\])?(?:\s+\d+)?(?:\s+\w+)?(?:\s+\d{4})?\s*',
            '',
            text,
            flags=re.IGNORECASE
        )
        return text.strip()

    def normalize_all_caps_words(text: str) -> str:
        words = text.split()
        normalized = []
        for w in words:
            if w.isupper() and len(w) > 1:
                normalized.append(w.capitalize())
            else:
                normalized.append(w)
        return " ".join(normalized)

    def looks_like_title(line: str) -> bool:
        t = _strip_markup(re.sub(r'^\s*#*\s*', '', line)).strip()
        if not t:
            return False

        lower = t.lower()

        if re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', t):
            return False

        stripped_of_images = re.sub(r'!\[[^\]]*\]\([^)]+\)', '', t).strip()
        if not stripped_of_images:
            return False

        # Title nên có ít nhất 3 "word-like tokens"
        if len(re.findall(r'[A-Za-z][A-Za-z\-]+', stripped_of_images)) < 3:
            return False

        # Loại các nhãn mục đơn lẻ
        if any(lower == k or lower.startswith(k + ":") for k in [
            'abstract', 'introduction', 'references', 'index terms', 'keywords',
            'table of contents', 'acknowledgments', 'acknowledgements',
            'appendix', 'ccs concepts'
        ]):
            return False

        if re.fullmatch(r'\{\d+\}-+', t) or re.fullmatch(r'[-–—\s]+', t):
            return False

        if t.startswith('<span') or '@' in t:
            return False

        if len(re.findall(r'[A-Za-z][A-Za-z\-]+', t)) < 3 or len(t) < 20:
            return False

        return True

    def is_bad_author_chunk(text: str, title: str, org_keywords: set, academic_stopwords: set) -> bool:
        lower = text.lower()
        if any(k in lower for k in org_keywords):
            return True

        words = [w for w in re.findall(r'[a-z]+', lower) if len(w) > 1]
        if not words:
            return True

        if any(w in academic_stopwords for w in words):
            return True

        if title:
            title_words = set(re.findall(r'[a-z]+', title.lower()))
            if all(w in title_words for w in words):
                return True

        return False

    lines = markdown.splitlines()
    header_text = "\n".join(lines[:60])

    # =========================
    # TITLE
    # =========================
    title = ""
    title_idx = None

    for i, line in enumerate(lines[:40]):
        clean_line = re.sub(r'^\s*#*\s*', '', line).strip()
        if not clean_line:
            continue

        clean_line = clean_preprint_notices(clean_line)
        if not clean_line:
            continue

        candidate = _strip_markup(clean_line)
        if re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', candidate) or re.fullmatch(r'\{\d+\}-+', candidate):
            continue
        if candidate.startswith('{') or candidate.startswith('<span') or '@' in candidate:
            continue

        if looks_like_title(candidate):
            title = candidate
            title_idx = i
            break

    if not title:
        for i, line in enumerate(lines[:80]):
            clean_line = re.sub(r'^\s*#*\s*', '', line).strip()
            clean_line = clean_preprint_notices(clean_line)
            candidate = _strip_markup(clean_line)

            if (
                candidate
                and not re.fullmatch(r'!\[[^\]]*\]\([^)]+\)', candidate)
                and not re.fullmatch(r'\{\d+\}-+', candidate)
                and not candidate.startswith('{')
                and not candidate.startswith('<span')
                and '@' not in candidate
                and len(candidate) >= 25
                and len(re.findall(r'[A-Za-z][A-Za-z\-]+', candidate)) >= 4
            ):
                title = candidate
                title_idx = i
                break

    # =========================
    # YEAR
    # =========================
    year = 2024
    has_year_from_file = False

    if filename:
        filename_match = re.search(r'^(\d{2})\d{2}', os.path.basename(filename))
        if filename_match:
            year = 2000 + int(filename_match.group(1))
            has_year_from_file = True

    if not has_year_from_file:
        arxiv_match = re.search(r'(?:arXiv|arxiv)[\s:]*(\d{2})\d{2}\.\d+', header_text, re.IGNORECASE)
        if arxiv_match:
            year = 2000 + int(arxiv_match.group(1))
        else:
            general_year_match = re.search(r'\b(199\d|20[0-2]\d)\b', header_text)
            if general_year_match:
                year = int(general_year_match.group(1))

    # =========================
    # AUTHORS
    # =========================
    org_keywords = {
        'university', 'institute', 'department', 'school', 'lab', 'laboratory',
        'center', 'centre', 'research', 'national', 'computational', 'sciences',
        'college', 'ministry', 'agency', 'organization', 'corporation',
        'company', 'foundation', 'academy', 'hospital', 'clinic',
        'independent', 'researcher', 'united', 'states', 'usa', 'uk',
        'china', 'germany', 'france', 'japan', 'canada', 'australia',
        'additional', 'key', 'words', 'phrases', 'ccs', 'concepts',
        'facebook', 'google', 'microsoft', 'ibm', 'amazon', 'nvidia'
    }

    academic_stopwords = {
        'report', 'technical', 'preprint', 'survey', 'system', 'analysis', 'experience',
        'introduction', 'abstract', 'proceedings', 'journal', 'conference', 'review',
        'evaluation', 'framework', 'approach', 'model', 'models', 'systems', 'application',
        'applications', 'architecture', 'architectures', 'performance', 'generation',
        'retrieval', 'augmented', 'large', 'language', 'knowledge', 'intensive',
        'task', 'tasks', 'learning', 'deep', 'networks', 'neural', 'efficient', 'robust',
        'ieee', 'acm', 'arxiv', 'volume', 'issue', 'transactions', 'symposium', 'workshop'
    }

    authors = []
    start = title_idx + 1 if title_idx is not None else 0
    end = min(start + 25, len(lines))

    # Regex cho tên người:
    # - John Doe
    # - J. Doe
    # - A. A. Khan
    # - Mary-Anne Smith
    name_pattern = re.compile(
        r'\b(?:[A-Z][a-z]+(?:-[A-Z][a-z]+)?|[A-Z](?:\.)?)'
        r'(?:\s+(?:[A-Z][a-z]+(?:-[A-Z][a-z]+)?|[A-Z](?:\.)?))+'
    )

    all_names = []

    for line in lines[start:end]:
        raw = _strip_markup(line).strip()
        if not raw:
            continue

        lower = raw.lower()
        if any(k in lower for k in [
            'abstract', 'keywords', 'index terms', 'introduction',
            'references', 'acknowledgment', 'acknowledgements',
            'footnote', 'additional key words'
        ]):
            break

        raw_clean = re.sub(r'</?sup>', ' ', raw)
        raw_clean = re.sub(r'</?sub>', ' ', raw_clean)
        raw_clean = re.sub(r'\([^)]*\)', '', raw_clean)
        raw_clean = re.sub(r'[\w\.-]+@[\w\.-]+', '', raw_clean)
        raw_clean = re.sub(r'[^a-zA-Z,;\s\.\-]', '', raw_clean)
        raw_clean = re.sub(r'\s+', ' ', raw_clean).strip()

        raw_clean = normalize_all_caps_words(raw_clean)

        names = name_pattern.findall(raw_clean)
        if not names:
            continue

        current_line_names = []
        for n in names:
            n = re.sub(r'\s+', ' ', n).strip()
            if len(n.split()) < 2:
                continue
            if is_bad_author_chunk(n, title, org_keywords, academic_stopwords):
                continue
            current_line_names.append(n)

        if current_line_names:
            all_names.extend(current_line_names)

    if all_names:
        seen = set()
        unique_names = []
        for n in all_names:
            if n not in seen:
                seen.add(n)
                unique_names.append(n)
        # authors = unique_names[:5]

    # =========================
    # FALLBACK AUTHORS
    # =========================
    if not authors:
        search_start = title_idx + 1 if title_idx is not None else 0
        candidate_names = []

        for line in lines[search_start:min(search_start + 30, len(lines))]:
            raw = _strip_markup(line).strip()
            if not raw or '@' in raw:
                continue

            lower = raw.lower()
            if any(k in lower for k in [
                'abstract', 'keywords', 'introduction',
                'references', 'additional key words'
            ]):
                break

            raw_clean = re.sub(r'\([^)]*\)', '', raw)
            raw_clean = re.sub(r'[\w\.-]+@[\w\.-]+', '', raw_clean)
            parts = re.split(r'[;,]|\band\b', raw_clean)

            for part in parts:
                part = part.strip()
                if not part:
                    continue

                part = re.sub(r'\s*[\d\*†‡]+$', '', part).strip()
                if not part:
                    continue

                words = part.split()
                if len(words) < 2:
                    continue

                cap_words = [w for w in words if w and w[0].isupper()]
                if len(cap_words) < 2:
                    continue

                part_lower = part.lower()
                part_words = [w for w in re.findall(r'[a-z]+', part_lower) if len(w) > 1]

                if any(w in academic_stopwords for w in part_words):
                    continue
                if any(k in part_lower for k in org_keywords):
                    continue

                if title:
                    title_words = set(re.findall(r'[a-z]+', title.lower()))
                    if part_words and all(w in title_words for w in part_words):
                        continue

                candidate_names.append(part)

        if candidate_names:
            seen = set()
            authors = [n for n in candidate_names if not (n in seen or seen.add(n))][:5]

    return {
        "title": title,
        "authors": authors,
        "year": year,
        "venue": "arXiv",
    }

def extract_sections(markdown: str) -> dict:
    """Trích xuất raw sections từ markdown."""
    text = markdown.replace('\r\n', '\n')
    lines = text.split('\n')
    headings = _extract_raw_headings(lines)

    if not headings:
        return {}

    sections = {}
    for idx, (start_line, title) in enumerate(headings):
        if idx == 0 and start_line < 15:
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
    Universal Academic Paper Parser với TOTAL BUDGET CAP.
    Đảm bảo tổng output không vượt quá MAX_TOTAL_CHARS để tránh tràn context window.
    """
    # === 1. SECTION ALIASES ===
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

    # === 2. NORMALIZE & MERGE ===
    normalized_sections = {}
    custom_sections = {}

    for key, content in raw_sections.items():
        if not content:
            continue
        key_norm = _normalize_heading(key).lower()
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

    # === 3. SMART BUDGET ALLOCATION ===
    total_paper_len = len(markdown) if markdown else 300000
    
    # Tăng mạnh budget cho các section quan trọng
    budgets = {
        "abstract": 2000, 
        "introduction": 6000, 
        "background": 6000,
        "methods": 15000,
        "experiments": 10000,
        "results": 10000,
        "discussion": 4000, 
        "conclusion": 2000,
    }

    if paper_type == "survey":
        budgets.update({
            "background": 12000, 
            "methods": 20000,
            "experiments": 5000,
            "discussion": 8000,
        })

    # Custom section budget 
    custom_budget = min(3000, max(1000, total_paper_len // 30))
    for custom_key in custom_sections.keys():
        budgets[custom_key] = custom_budget

    # === 4. EXTRACT & TRUNCATE ===
    def process(text, budget):
        if not text:
            return ""
        truncated = text[:budget]
        if len(text) > budget:
            cut = max(truncated.rfind("."), truncated.rfind("?"), truncated.rfind("!"))
            if cut > budget * 0.6:
                truncated = truncated[:cut + 1]
        return clean_text_for_llm(truncated)

    final_sections = {}
    total_extracted = 0

    # === CRITICAL: MAX_TOTAL_CHARS để tránh tràn context window ===
    # Đặt tổng budget tối đa = 7000 chars (~1750 tokens)
    # Đảm bảo input cho LLM (tool output + prompt + schema) < 8K tokens
    MAX_TOTAL_CHARS = 36000

    standard_order = [
        "abstract", "introduction", "background", "methods", 
        "experiments", "results", "discussion", "conclusion"
    ]

    # Ưu tiên standard sections trước
    for sec in standard_order:
        if total_extracted >= MAX_TOTAL_CHARS:
            break
        if sec in normalized_sections:
            remaining = MAX_TOTAL_CHARS - total_extracted
            budget = min(budgets.get(sec, 800), remaining)
            if budget < 200:
                break
            txt = process(normalized_sections[sec], budget)
            if len(txt) > 50:
                final_sections[sec] = txt
                total_extracted += len(txt)

    # Sau đó mới thêm custom sections nếu còn budget
    for sec, content in custom_sections.items():
        if total_extracted >= MAX_TOTAL_CHARS:
            break
        remaining = MAX_TOTAL_CHARS - total_extracted
        budget = min(budgets.get(sec, 400), remaining)
        if budget < 200:
            break
        txt = process(content, budget)
        if len(txt) > 80:
            final_sections[sec] = txt
            total_extracted += len(txt)

    # === 5. ULTIMATE FALLBACK ===
    if len(final_sections) < 2:
        all_content = "\n\n".join(raw_sections.values())
        txt = process(all_content, min(4000, MAX_TOTAL_CHARS))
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
    
    # Trích xuất metadata (Hãy đảm bảo hàm này đã được giới hạn scan 20 dòng đầu)
    metadata = extract_metadata(markdown, filename=path.name)
    print(f"[green]   Title: {metadata['title'][:60]}...[/green]")

    raw_sections = extract_sections(markdown)

    title_lower = (metadata.get("title") or "").lower()
    paper_type = "survey" if any(k in title_lower for k in ["survey", "review", "overview", "taxonomy"]) else "research"

    if not raw_sections:
        print(f"[yellow]   ⚠ Không tách được section theo heading. Áp dụng Dynamic Chunking Tối Ưu...[/yellow]")
        
        total_chars = len(markdown)
        
        # TĂNG DUNG LƯỢNG CHUNK ĐỂ TRÁNH MẤT BẢNG DATASET/BENCHMARK
        if paper_type == "survey":
            n_chunks = 8 if total_chars > 100000 else 4
            chunk_size = 8000 if total_chars > 100000 else 4000
            raw_sections = fallback_chunking(markdown, n_chunks=n_chunks, chunk_size=chunk_size)
        else:
            n_chunks = 6 if total_chars > 100000 else 4
            chunk_size = 6000 if total_chars > 100000 else 3000
            raw_sections = fallback_chunking(markdown, n_chunks=n_chunks, chunk_size=chunk_size)

    # Đảm bảo biến paper_type được truyền vào đây để process_paper_sections 
    # gọi clean_text_for_llm(text, paper_type=paper_type) một cách chính xác.
    result = process_paper_sections(raw_sections, metadata, paper_type, markdown)
    print(f"[green]   📦 Extracted: {result['extracted_length']} chars (compression: {result['compression_ratio']})[/green]")
    return result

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