from crewai.tools import tool
from ddgs import DDGS
from pydantic import BaseModel, Field
from typing import List

class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str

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
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
            return [
                {
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", ""),
                }
                for r in results
            ]
    except Exception as e:
        return [{"error": str(e)}]

@tool("DuckDuckGo Scholar Search")
def ddg_scholar_search(query: str, max_results: int = 5) -> List[dict]:
    """
    Search specifically for academic papers using DuckDuckGo with 'site:' operator.
    Better for finding research papers than general search.
    """
    scholar_query = f"{query} site:arxiv.org OR site:scholar.google.com OR site:semanticscholar.org"
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(scholar_query, max_results=max_results))
            return [
                {
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", ""),
                }
                for r in results
            ]
    except Exception as e:
        return [{"error": str(e)}]
    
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