import os
from crewai import LLM
from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=True)

# Lần chạy đầu CrewAI hỏi "view traces? [y/N]" trong terminal. Luồng input() đó không bao giờ
# kết thúc và làm bước import Marker treo vô hạn trên Windows. Biến này tắt câu hỏi.
os.environ.setdefault("CREWAI_TESTING", "true")

# Trên Windows "localhost" thử IPv6 trước, mỗi kết nối mới mất thêm 2 giây
OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").replace("//localhost", "//127.0.0.1")
os.environ["OLLAMA_API_BASE"] = OLLAMA_BASE  # litellm đọc biến này khi hỏi thông tin model
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:14b-instruct-q5_K_M") 

# LLM chính: Dùng cho Analyzer
primary_llm = LLM(
    model=f"ollama/{OLLAMA_MODEL}",
    base_url=OLLAMA_BASE,
    temperature=0.1,
    timeout=300,
    num_ctx=12288,  # đủ cho paper 36000 ký tự; lớn hơn thì ít phần của model nằm vừa GPU, chậm hơn
    max_tokens=4096,
    top_p=0.9,
    repeat_penalty=1.1,
    num_retries=0  
)

# LLM sáng tạo: Dùng cho Synthesizer
creative_llm = LLM(
    model="groq/openai/gpt-oss-120b",
    api_key=os.getenv("GROQ_API_KEY"),
    temperature=0.3,
    timeout=120,
    num_retries=2    
)

# Groq dừng ở 3072 token, tính cả phần suy luận ẩn: suy luận nhiều thì bài sửa bị cắt giữa chừng
revision_llm = LLM(
    model=creative_llm.model,
    api_key=os.getenv("GROQ_API_KEY"),
    temperature=0.3,
    timeout=120,
    num_retries=2,
    reasoning_effort="low"
)

backup_llm = (
    LLM(
        model="groq/qwen/qwen3.8-27b",
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0.1,
        timeout=120,
        num_retries=2
    )
    if os.getenv("GROQ_API_KEY")
    else primary_llm
)

# LLM phản biện: model 14B chạy máy nhà chê nhầm bài đúng và bỏ lọt lỗi thật khi bài có nhiều số liệu.
# Groq miễn phí từ chối nếu câu trả lời có thể dài quá 1000 token.
critic_llm = (
    LLM(model=backup_llm.model, api_key=os.getenv("GROQ_API_KEY"), temperature=0.1, timeout=60, max_tokens=900)
    if os.getenv("GROQ_API_KEY")
    else primary_llm
)

def get_llm(tier: str = "primary") -> LLM:
    if tier == "critic":
        return critic_llm
    if tier == "backup":
        return backup_llm
    if tier == "revision":
        return revision_llm
    if tier == "creative":
        return creative_llm
    return primary_llm