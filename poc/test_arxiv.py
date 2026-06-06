# poc/test_arxiv.py
import arxiv
from rich import print

def search_arxiv(query: str, max_results: int = 5):
    client = arxiv.Client()
    search = arxiv.Search(
        query=query,
        max_results=max_results,
        sort_by=arxiv.SortCriterion.Relevance
    )
    
    papers = []
    for result in client.results(search):
        papers.append({
            "arxiv_id": result.entry_id.split("/")[-1],
            "title": result.title,
            "authors": [a.name for a in result.authors[:5]],
            "published": result.published.strftime("%Y-%m-%d"),
            "abstract": result.summary[:300] + "...",
            "pdf_url": result.pdf_url,
            "categories": result.categories,
        })
    return papers

if __name__ == "__main__":
    papers = search_arxiv("Retrieval Augmented Generation", max_results=5)
    for p in papers:
        print(f"[bold cyan]{p['title']}[/]")
        print(f"  ID: {p['arxiv_id']} | Year: {p['published']}")
        print(f"  Authors: {', '.join(p['authors'])}\n")