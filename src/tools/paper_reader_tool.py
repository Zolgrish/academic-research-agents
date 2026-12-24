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

def extract_metadata(markdown: str, filename: str = "") -> dict:
    """
    Trích xuất metadata cơ bản từ markdown.
    Mục tiêu:
    - Tìm title tương đối ổn định ở đầu file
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

    lines = markdown.splitlines()
    header_text = "\n".join(lines[:60])

    # =========================
    # TITLE
    # =========================
    title = ""

    for line in lines[:40]:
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
            break

    if not title:
        for line in lines[:80]:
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

    return {
        "title": title,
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
        end_line = headings[idx + 1][0] if idx + 1 < len(headings) else len(lines)
        content = "\n".join(lines[start_line + 1:end_line]).strip()
        
        # Dọn markup rác
        content = re.sub(r'\{\d+\}-+', '', content)
        content = re.sub(r'<span[^>]*></span>', '', content)
        content = re.sub(r'!?\[[^\]]*\]\([^)]+\)', '', content)

        if idx == 0 and start_line < 15 and _normalize_heading(title).lower() != "abstract":
            # Dưới tên paper là tác giả, nhưng nhiều paper để abstract ngay sau đó mà không có heading
            abstract = re.search(r'\babstract\b\W*', content, re.IGNORECASE)
            if not abstract:
                continue
            title, content = "Abstract", content[abstract.end():]

        if content:
            sections[title] = f"{sections[title]}\n\n{content}" if title in sections else content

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

        if key_norm in ("references", "bibliography"):
            continue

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
    # 36000 chars (~9000 tokens) để cả prompt vừa num_ctx của Ollama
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
