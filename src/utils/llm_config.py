import os
from crewai import LLM
from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=True)

OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")

primary_llm = LLM(
    model=f"ollama/{OLLAMA_MODEL}",
    base_url=OLLAMA_BASE,
    temperature=0.0,
    timeout=300,
    keep_alive="5m",
)

fast_llm = LLM(
    model=f"ollama/{OLLAMA_MODEL}",
    base_url=OLLAMA_BASE,
    temperature=0.0,
    timeout=120,
    keep_alive="5m",
)

backup_llm = (
    LLM(
        model="groq/qwen-qwq-32b",
        api_key=os.getenv("GROQ_API_KEY"),
        temperature=0.0,
        timeout=120,
    )
    if os.getenv("GROQ_API_KEY")
    else primary_llm
)

def get_llm(tier: str = "primary") -> LLM:
    if tier == "fast":
        return fast_llm
    if tier == "backup":
        return backup_llm
    return primary_llm