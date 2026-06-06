# poc/test_pdf_parsers.py
import time
from pathlib import Path
from rich import print

PDF_PATH = "data/papers/attention.pdf"

# ===== PARSER 1: PyMuPDF4LLM (nhanh, nhẹ) =====
def test_pymupdf4llm():
    import pymupdf4llm
    
    start = time.time()
    # Thêm show_progress để xem chi tiết
    md_text = pymupdf4llm.to_markdown(
        "data/papers/attention.pdf",
        show_progress=True,
        page_chunks=True,  # Trả về từng page
    )
    
    # Gộp các pages lại
    full_text = "\n\n".join([page["text"] for page in md_text])
    duration = time.time() - start
    
    return full_text, duration

# ===== PARSER 2: Marker (chất lượng cao, nặng, dùng GPU) =====
# ===== PARSER 2: Marker (API MỚI NHẤT + GPU RTX 5070) =====
def test_marker():
    from marker.converters.pdf import PdfConverter
    from marker.models import create_model_dict
    from marker.config.parser import ConfigParser
    from marker.output import text_from_rendered
    import torch
    import os
    
    start = time.time()
    
    # 1. Check GPU & Dtype
    device = "cuda" if torch.cuda.is_available() else "cpu"
    # bfloat16 chỉ được hỗ trợ tốt trên GPU, CPU vẫn cần float32
    dtype = torch.bfloat16 if device == "cuda" else torch.float32 
    
    print(f"[cyan]Marker đang chạy trên: {device} (dtype: {dtype})[/]")
    if device == "cpu":
        print("[red]⛔ Lỗi: Chưa cài PyTorch CUDA. Marker sẽ chạy cực chậm trên CPU![/]")
    
    # 2. Cấu hình Marker
    config = {
        "output_format": "markdown",
        "paginate_output": True,
    }
    config_parser = ConfigParser(config)
    
    # 3. Tải models (Truyền thẳng device và dtype để tránh lỗi ép float32 trên GPU)
    print("[cyan]Đang tải Marker models...[/]")
    artifacts = create_model_dict(device=device, dtype=dtype) 
    
    # 4. Khởi tạo Converter
    converter = PdfConverter(
        config=config_parser.generate_config_dict(),
        artifact_dict=artifacts,
    )
    
    # 5. Tiến hành Parse
    rendered = converter("data/papers/attention.pdf")
    text, _, images = text_from_rendered(rendered)
    
    duration = time.time() - start
    return text, duration

# ===== PARSER 3: PyPDF (baseline, không dùng thực tế) =====
def test_pypdf():
    from pypdf import PdfReader
    start = time.time()
    reader = PdfReader(PDF_PATH)
    text = "\n".join([page.extract_text() for page in reader.pages])
    duration = time.time() - start
    return text, duration

if __name__ == "__main__":
    for name, fn in [("PyMuPDF4LLM", test_pymupdf4llm), 
                     ("Marker", test_marker),
                     ("PyPDF", test_pypdf)]:
        try:
            text, dur = fn()
            print(f"\n[bold cyan]{name}[/] - {dur:.2f}s - {len(text)} chars")
            print(text[:500])
            print("---")
        except Exception as e:
            print(f"[red]{name} FAILED: {e}[/]")