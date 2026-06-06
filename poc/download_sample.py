import httpx
from pathlib import Path

papers_dir = Path("data/papers")
papers_dir.mkdir(parents=True, exist_ok=True)

# Paper kinh điển: "Attention Is All You Need"
url = "https://arxiv.org/pdf/1706.03762"
response = httpx.get(url, follow_redirects=True, timeout=30)
(papers_dir / "attention.pdf").write_bytes(response.content)
print(f"Downloaded: {len(response.content)} bytes")