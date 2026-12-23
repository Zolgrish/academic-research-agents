from crewai.tools import tool
from ddgs import DDGS
from ddgs.exceptions import DDGSException
from typing import List

def _search(query: str, max_results: int) -> List[dict]:
    with DDGS() as ddgs:
        return [
            {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
            for r in ddgs.text(query, max_results=max_results)
        ]

@tool("DuckDuckGo Search")
def ddg_search(query: str, max_results: int = 5) -> List[dict]:
    """
    Search the web using DuckDuckGo. Free, no API key required.
    Use this to find academic papers, news, or general information.
    
    Args:
        query: The search query string
        max_results: Maximum number of results (default 5)
    
    Returns:
        List of search results with title, url, and snippet
    """
    try:
        return _search(query, max_results)
    except Exception as e:
        return [{"error": str(e)}]

@tool("DuckDuckGo Scholar Search")
def ddg_scholar_search(query: str, max_results: int = 10) -> List[dict]:
    """
    Search arXiv papers using DuckDuckGo. Better for finding research papers than general search.
    Give only the subject as the query, without any 'site:' operator.
    """
    error = "No arXiv papers found."
    # DDGS chọn ngẫu nhiên máy tìm kiếm phía sau, có lúc trả về rỗng dù chủ đề có nhiều paper
    for _ in range(3):
        try:
            results = [r for r in _search(f"{query} site:arxiv.org", max(max_results, 10)) if "arxiv.org" in r["url"]]
            if results:
                return results
        except DDGSException as e:
            error = str(e)
    return [{"error": error}]
    
# ===== TEST BLOCK =====
if __name__ == "__main__":
    from rich import print
    
    print("[bold cyan]🔍 Test 1: DuckDuckGo Search[/]")
    results = ddg_search.run(query="Retrieval Augmented Generation paper", max_results=3)
    for i, r in enumerate(results, 1):
        print(f"\n[bold green]{i}. {r['title']}[/]")
        print(f"   URL: {r['url']}")
        print(f"   {r['snippet'][:150]}...")
    
    print("\n[bold cyan]📚 Test 2: Scholar Search[/]")
    results2 = ddg_scholar_search.run(query="transformer attention mechanism", max_results=3)
    for i, r in enumerate(results2, 1):
        print(f"\n[bold green]{i}. {r['title']}[/]")
        print(f"   URL: {r['url']}")