# src/tools/paper_reader_tool.py
"""
Smart paper reader tool - Phiên bản ROBUST (Trâu bò)
Sử dụng thuật toán Landmark & Slice để không bao giờ bỏ sót section,
bất chấp file Markdown có nhiều dấu ngắt trang hay format lộn xộn.
"""
import re
from pathlib import Path
from crewai.tools import tool
from rich import print

def clean_text_for_llm(text: str) -> str:
    """Làm sạch text để tránh lỗi JSON Parser của CrewAI"""
    text = re.sub(r'\$\$.*?\$\$', '[MATH_EQUATION]', text, flags=re.DOTALL)
    text = re.sub(r'\\\[.*?\\\]', '[MATH_EQUATION]', text, flags=re.DOTALL)
    text = re.sub(r'\$[^$]+\$', '[MATH]', text)
    text = re.sub(r'\\\(.*?\\\)', '[MATH]', text, flags=re.DOTALL)
    text = text.replace('{', '(').replace('}', ')')
    text = re.sub(r'\[\d+(?:[,\s\-]*\d+)*\]', '', text)
    text = re.sub(r'\[#page-\d+-\d+\]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

def extract_metadata(markdown: str) -> dict:
    """Trích xuất Metadata thông minh, bỏ qua các dòng rác"""
    lines = markdown.split('\n')
    
    # 1. Title (Tìm dòng text dài đầu tiên, không phải số, không phải rác)
    title = ""
    for line in lines[:20]:
        line = line.strip()
        if not line: continue
        if line.startswith('{') and '---' in line: continue
        if line.startswith('<span'): continue
        if len(line) > 15 and not line[0].isdigit():
            title = line.lstrip('#').strip()
            break
            
    # 2. Authors (Tìm các cụm từ viết hoa liên tiếp)
    authors = []
    author_text = " ".join(lines[:15])
    clean_text = re.sub(r'[†‡*?§¶\d]', ' ', author_text)
    names = re.findall(r'[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]+)+', clean_text)
    if names:
        authors = names[:5]
        
    # 3. Year (Tìm tất cả năm 20xx ở đầu file, lấy năm nhỏ nhất - thường là năm publish gốc)
    year = 2024
    years = re.findall(r'\b(20[0-2]\d)\b', "\n".join(lines[:30]))
    if years:
        year = min(int(y) for y in years)
        
    return {
        "title": title,
        "authors": authors,
        "year": year,
        "venue": "arXiv"
    }

def extract_sections(markdown: str) -> dict:
    """Thuật toán Landmark & Slice: Tìm heading và cắt text ở giữa"""
    text = markdown.replace('\r\n', '\n')
    
    # Định nghĩa các mốc heading (Linh hoạt với cả có/không có dấu #, có/không có số thứ tự)
    heading_patterns = [
        ("abstract", r"(?im)^\s*#*\s*Abstract\s*$"),
        ("introduction", r"(?im)^\s*#*\s*(?:1\.?\s+)?Introduction\s*$"),
        ("methods", r"(?im)^\s*#*\s*(?:2\.?\s+)?(?:Methods|Methodology|Approach|Models)\s*$"),
        ("experiments", r"(?im)^\s*#*\s*(?:3\.?\s+)?(?:Experiments|Experimental\s+Setup)\s*$"),
        ("results", r"(?im)^\s*#*\s*(?:4\.?\s+)?(?:Results|Findings)\s*$"),
        ("related_work", r"(?im)^\s*#*\s*(?:5\.?\s+)?Related\s+Work\s*$"), # Dùng làm mốc chặn
        ("conclusion", r"(?im)^\s*#*\s*(?:5\.?\s+|6\.?\s+)?(?:Discussion|Conclusion|Broader\s+Impact|Limitations)\s*$"),
        ("references", r"(?im)^\s*#*\s*References\s*$"), # Dùng làm mốc chặn cuối
    ]
    
    # Tìm tất cả vị trí các heading
    matches = []
    for section_name, pattern in heading_patterns:
        for m in re.finditer(pattern, text):
            matches.append((m.start(), m.end(), section_name))
            
    # Sắp xếp theo thứ tự xuất hiện trong file
    matches.sort(key=lambda x: x[0])
    
    sections = {}
    for i in range(len(matches)):
        start_idx = matches[i][1] # Bắt đầu từ ngay sau heading
        end_idx = matches[i+1][0] if i+1 < len(matches) else len(text) # Kết thúc trước heading tiếp theo
        
        section_name = matches[i][2]
        if section_name in ["references", "related_work"]:
            continue # Bỏ qua các phần không cần extract
            
        if section_name not in sections:
            content = text[start_idx:end_idx].strip()
            # Dọn dẹp dấu ngắt trang và span HTML rác
            content = re.sub(r'\{\d+\}-+', '', content)
            content = re.sub(r'<span[^>]*></span>', '', content)
            sections[section_name] = content

    return sections

@tool("Read Paper Sections")
def read_paper_sections(markdown_path: str) -> dict:
    """
    Read and extract key sections from a parsed academic paper (Markdown format).
    Sử dụng thuật toán Landmark & Slice để đảm bảo không bỏ sót section.
    """
    path = Path(markdown_path)
    if not path.exists():
        return {"error": f"File not found: {markdown_path}"}
    
    try:
        markdown = path.read_text(encoding='utf-8')
    except Exception as e:
        return {"error": str(e)}
    
    print(f"[cyan]📖 Reading paper: {path.name} ({len(markdown)} chars)[/cyan]")
    
    metadata = extract_metadata(markdown)
    print(f"[green]  Title: {metadata['title'][:60]}...[/green]")
    
    raw_sections = extract_sections(markdown)
    
    # Áp dụng Budget và Clean text
    SECTION_BUDGETS = {
        "abstract": 1500, "introduction": 2000, "methods": 3000,
        "experiments": 2000, "results": 2000, "conclusion": 1500,
    }
    
    final_sections = {}
    total_extracted = 0
    
    for section_name, budget in SECTION_BUDGETS.items():
        if section_name in raw_sections:
            raw_text = raw_sections[section_name]
            # Cắt ngắn nếu quá dài
            if len(raw_text) > budget:
                # Cắt ở dấu chấm cuối cùng để trọn câu
                cut_point = raw_text[:budget].rfind('.')
                if cut_point > budget * 0.5:
                    truncated = raw_text[:cut_point + 1]
                else:
                    truncated = raw_text[:budget] + "..."
            else:
                truncated = raw_text
                
            cleaned = clean_text_for_llm(truncated)
            final_sections[section_name] = cleaned
            total_extracted += len(cleaned)
            print(f"[green]  ✓ {section_name}: {len(cleaned)} chars[/green]")
        else:
            print(f"[yellow]  ⚠ {section_name}: not found[/yellow]")
            
    return {
        "metadata": metadata,
        "sections": final_sections,
        "full_length": len(markdown),
        "extracted_length": total_extracted,
        "compression_ratio": f"{total_extracted / len(markdown) * 100:.1f}%"
    }

@tool("Get Paper Full Text")
def get_paper_full_text(markdown_path: str, max_chars: int = 6000) -> str:
    """Get the full text of a paper, truncated to fit context window."""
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

# ===== TEST BLOCK =====
if __name__ == "__main__":
    test_file = "data/markdown/2005.11401_8ead8de4.md"
    
    if not Path(test_file).exists():
        print(f"[red]❌ Test file not found: {test_file}[/red]")
    else:
        print("[bold cyan]🧪 Testing Paper Reader Tool (Robust Landmark & Slice)[/bold cyan]\n")
        
        print("[bold]Test 1: Read Paper Sections[/bold]")
        # Gọi qua .run() của CrewAI tool
        result = read_paper_sections.run(markdown_path=test_file)
        
        if "error" not in result:
            print(f"\n[bold green]✅ Metadata:[/bold green]")
            for k, v in result["metadata"].items(): 
                print(f"  {k}: {v}")
            
            print(f"\n[bold green]✅ Sections extracted:[/bold green]")
            for name, content in result["sections"].items():
                print(f"  [cyan]{name}[/cyan]: {len(content)} chars")
                print(f"    [dim]{content[:100].replace(chr(10), ' ')}...[/dim]")