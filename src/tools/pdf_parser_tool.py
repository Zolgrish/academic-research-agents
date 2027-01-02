import gc
import hashlib
import re
from functools import lru_cache
import httpx
from pathlib import Path
from crewai.tools import tool
from rich import print
import pymupdf4llm

# Định nghĩa đường dẫn lưu trữ
PAPERS_DIR = Path("data/papers")
MARKDOWN_DIR = Path("data/markdown")
PAPERS_DIR.mkdir(parents=True, exist_ok=True)
MARKDOWN_DIR.mkdir(parents=True, exist_ok=True)

def _get_filename_from_url(url: str, ext: str = ".pdf") -> str:
    """Tạo tên file ổn định từ URL"""
    url_hash = hashlib.md5(url.encode()).hexdigest()[:8]
    if "arxiv.org" in url:
        arxiv_id = url.split("/")[-1].replace(".pdf", "")
        return f"{arxiv_id}_{url_hash}{ext}"
    return f"paper_{url_hash}{ext}"

@tool("Download PDF Paper")
def download_pdf_tool(url: str) -> str:
    """
    Download a PDF paper from a URL and save it to the local data/papers directory.
    Args:
        url: The direct URL to the PDF file (e.g., https://arxiv.org/pdf/xxxx.xxxxx).
    Returns:
        The local file path of the downloaded PDF, or an error message.
    """
    filename = _get_filename_from_url(url, ".pdf")
    pdf_path = PAPERS_DIR / filename
    
    if pdf_path.exists():
        print(f"[yellow]📦 PDF already exists: {pdf_path.name}[/yellow]")
        return str(pdf_path)
        
    # Tải vào file .part rồi mới đổi tên, để file tải dở không bị coi là đã có sẵn
    part_path = pdf_path.with_suffix(".part")
    try:
        print(f"[cyan]⬇️ Downloading: {url}[/cyan]")
        headers = {"User-Agent": "Mozilla/5.0 (ScholarBot/1.0)"}
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            with client.stream("GET", url, headers=headers) as resp:
                resp.raise_for_status()
                with open(part_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=8192):
                        f.write(chunk)
        part_path.replace(pdf_path)
        print(f"[green]✅ Downloaded: {pdf_path.name} ({pdf_path.stat().st_size / 1024:.1f} KB)[/green]")
        return str(pdf_path)
    except Exception as e:
        part_path.unlink(missing_ok=True)
        print(f"[red]❌ Download failed: {e}[/red]")
        return f"Error downloading PDF: {str(e)}"

def markdown_path_for(pdf_path: str) -> Path:
    return MARKDOWN_DIR / f"{Path(pdf_path).stem}.md"


@lru_cache(maxsize=1)
def _marker_models() -> dict:
    """Nạp model Marker một lần cho nhiều PDF. Xong việc phải gọi release_marker_vram()."""
    from marker.models import create_model_dict
    return create_model_dict()


def release_marker_vram() -> None:
    """Trả VRAM lại cho Ollama; nếu không, model 14B chỉ nằm một nửa trên GPU và chạy chậm."""
    if _marker_models.cache_info().currsize:
        import torch
        _marker_models.cache_clear()
        gc.collect()
        torch.cuda.empty_cache()


@tool("Parse PDF to Markdown")
def parse_pdf_tool(pdf_path: str) -> str:
    """
    Parse a local PDF file into clean Markdown format. 
    Automatically tries Marker (GPU, keeps LaTeX) first, falls back to PyMuPDF4LLM (CPU) if it fails.
    Args:
        pdf_path: The local path to the PDF file.
    Returns:
        The path to the saved Markdown file, or an error message.
    """
    path = Path(pdf_path)
    if not path.exists():
        return f"Error: File not found at {pdf_path}"
        
    md_path = markdown_path_for(pdf_path)
    
    if md_path.exists():
        print(f"[yellow]📦 Markdown already exists: {md_path.name}[/yellow]")
        return str(md_path)

    md_text = ""
    
    # === 1. TRY MARKER (Premium quality, GPU RTX 5070) ===
    try:
        print("[cyan]🚀 Attempting to parse with Marker (GPU)...[/cyan]")
        from marker.converters.pdf import PdfConverter
        from marker.config.parser import ConfigParser
        from marker.output import text_from_rendered
        
        # PDF arXiv có sẵn lớp chữ, OCR lại chậm gấp 4-5 lần. Chỉ OCR khi gần như không có chữ (PDF scan).
        for disable_ocr in (True, False):
            config = {
                "output_format": "markdown",
                "paginate_output": True,
                "disable_ocr": disable_ocr,
                "pdftext_workers": 1,  # mặc định mở tiến trình con, trên Windows mỗi tiến trình chạy lại chương trình chính
            }
            converter = PdfConverter(
                config=ConfigParser(config).generate_config_dict(),
                artifact_dict=_marker_models(),
            )
            md_text, _, _ = text_from_rendered(converter(str(path)))
            if len(re.findall(r"[^\W\d_]{3,}", md_text)) > 100:
                break
        print("[bold green]✅ Marker parsing successful![/bold green]")
    except Exception as e:
        print(f"[yellow]⚠️ Marker failed ({type(e).__name__}). Falling back to PyMuPDF4LLM...[/yellow]")
        md_text = "" # Reset để trigger fallback
        
    # === 2. FALLBACK TO PYMUPDF4LLM (Fast, reliable, CPU) ===
    if not md_text:
        try:
            print("[cyan]📖 Parsing with PyMuPDF4LLM...[/cyan]")
            md_text = pymupdf4llm.to_markdown(str(path), show_progress=False)
            print("[green]✅ PyMuPDF4LLM parsing successful![/green]")
        except Exception as e:
            print(f"[red]❌ Both parsers failed: {e}[/red]")
            return f"Error parsing PDF: {str(e)}"
            
    # === 3. SAVE MARKDOWN ===
    md_path.write_text(md_text, encoding="utf-8")
    print(f"[bold green]💾 Saved Markdown: {md_path.name} ({len(md_text)} chars)[/bold green]")
    return str(md_path)