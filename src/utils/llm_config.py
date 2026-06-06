# ===== SUPPRESS LITELLM PROXY LOGS (Fix lỗi log rác vĩnh viễn) =====
import logging
logging.getLogger("litellm").setLevel(logging.CRITICAL)

import sys
import os

# Chặn LiteLLM import proxy modules
os.environ["LITELLM_LOG"] = "ERROR"
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

# Monkey-patch: giả lập các module proxy mà LiteLLM cố import
class _FakeModule:
    def __getattr__(self, name):
        return _FakeModule()
    def __call__(self, *args, **kwargs):
        return _FakeModule()

# List các module proxy mà LiteLLM cố import (sẽ còn nhiều nữa)
_proxy_modules = [
    "fastapi_sso", "fastapi_sso.sso", "fastapi_sso.sso.base",
    "prisma", "prisma.models",
    "google.cloud", "google.cloud.storage",
    "azure.storage", "azure.storage.blob",
    "s3fs", "boto3",
]
for mod in _proxy_modules:
    sys.modules[mod] = _FakeModule()
# ===== END SUPPRESS =====

from crewai import LLM
from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / '.env', override=True)

OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")

# ===== PRIMARY LLM =====
primary_llm = LLM(
    model=f"ollama/{OLLAMA_MODEL}",
    base_url=OLLAMA_BASE,
    temperature=0.3,
    timeout=300,
    keep_alive="0m",
)

# ===== FAST LLM =====
fast_llm = LLM(
    model=f"ollama/{OLLAMA_MODEL}",
    base_url=OLLAMA_BASE,
    temperature=0.0,
    timeout=120,
)

# ===== BACKUP LLM =====
backup_llm = (
    LLM(
        model="groq/qwen-qwq-32b",
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0.3,
    )
    if os.getenv("GROQ_API_KEY")
    else primary_llm
)

def get_llm(tier: str = "primary") -> LLM:
    if tier == "fast": return fast_llm
    if tier == "backup": return backup_llm
    return primary_llm

# ===== TEST CODE =====
if __name__ == "__main__":
    from rich import print
    
    print("[bold cyan]🧪 Testing LLM Configurations...[/]")
    print("[yellow]💡 Lưu ý: Lần chạy đầu tiên sẽ mất ~30-60s để Ollama nạp model vào VRAM RTX 5070.[/]\n")
    
    # WARM-UP: Gọi 1 câu cực ngắn để ép Ollama load model vào VRAM trước
    print("[bold]Đang khởi động Ollama (Warm-up)...[/]")
    try:
        primary_llm.call("Hi")
        print("[green]✅ Ollama đã sẵn sàng (Model đã nằm trong VRAM)![/]\n")
    except Exception as e:
        print(f"[red]❌ Không kết nối được Ollama: {e}[/]")
        print("[yellow]💡 Hãy đảm bảo đã chạy lệnh: ollama serve[/]")
        exit(1)

    # Test 1: Primary LLM
    print("[bold]Test 1: Primary LLM (Suy luận)[/]")
    try:
        response = primary_llm.call("Giải thích RAG trong 1 câu ngắn gọn.")
        print(f"[green]✅ Primary LLM OK:[/] {str(response)[:100]}...\n")
    except Exception as e:
        print(f"[red]❌ Primary LLM FAILED:[/] {e}\n")
    
    # Test 2: Fast LLM
    print("[bold]Test 2: Fast LLM (Toán học)[/]")
    try:
        response = fast_llm.call("15 * 4 = ? (chỉ trả lời con số)")
        print(f"[green]✅ Fast LLM OK:[/] {response}\n")
    except Exception as e:
        print(f"[yellow]⚠️ Fast LLM error:[/] {e}\n")
        
    print("[bold green]✨ Hoàn tất! Hệ thống đã sẵn sàng cho Search Agent.[/]")