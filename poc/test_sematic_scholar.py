# poc/test_semantic_scholar.py
from semanticscholar import SemanticScholar
from rich import print
import os
from dotenv import load_dotenv
import time

load_dotenv()

# Dùng API key để tăng rate limit
api_key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")
sch = SemanticScholar(api_key=api_key) if api_key else SemanticScholar()

def search_papers(query: str, limit: int = 10):
    """Search papers with rate limit handling"""
    try:
        results = sch.search_paper(
            query,
            limit=limit,
            fields=["title", "authors", "year", "citationCount", 
                    "abstract", "externalIds", "openAccessPdf"]
        )
        
        papers = []
        for paper in results:
            papers.append({
                "paper_id": paper.paperId,
                "title": paper.title,
                "year": paper.year,
                "citations": paper.citationCount,
                "authors": [a.name for a in paper.authors[:5]] if paper.authors else [],
                "has_pdf": paper.openAccessPdf is not None,
                "pdf_url": paper.openAccessPdf.get("url") if paper.openAccessPdf else None,
            })
        
        # Sort by citations
        return sorted(papers, key=lambda x: x["citations"] or 0, reverse=True)
        
    except Exception as e:
        print(f"[red]❌ Error: {e}[/]")
        return []

if __name__ == "__main__":
    print("[bold cyan]🔍 Searching Semantic Scholar...[/]\n")
    
    # Thêm delay để tránh rate limit
    time.sleep(2)
    
    papers = search_papers("transformer attention mechanism", limit=5)
    
    if papers:
        for i, p in enumerate(papers[:5], 1):
            print(f"[bold]{i}. {p['title']}[/] ({p['year']})")
            print(f"   Citations: {p['citations']} | PDF: {'✅' if p['has_pdf'] else '❌'}")
            if p['authors']:
                print(f"   Authors: {', '.join(p['authors'][:3])}")
            print()
    else:
        print("[yellow]⚠️ No results or API blocked. Try again later.[/]")