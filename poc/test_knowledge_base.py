import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.utils.knowledge_base import search_knowledge_base
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

def main():
    console.print(Panel("[bold cyan]🔍 DEMO LOCAL RAG: TRUY VẤN KHO TRI THỨC NỘI BỘ[/bold cyan]"))

    queries = [
        "What are the main limitations of current RAG systems?",
        "Which datasets are commonly used for multi-hop question answering?",
        "How does Modular RAG differ from Naive RAG?"
    ]

    for query in queries:
        console.print(f"\n[bold yellow]❓ User Query:[/bold yellow] '{query}'")

        results = search_knowledge_base(query, top_k=2)

        console.print(f"[dim]DEBUG: len(results) = {len(results)}[/dim]")

        if not results:
            console.print("[red]Không tìm thấy paper liên quan trong DB.[/red]")
            continue

        table = Table(title="📚 Top Relevant Papers from Local DB", show_lines=True)
        table.add_column("Year", style="cyan", width=6)
        table.add_column("Title", style="magenta")
        table.add_column("Relevance Score", style="green", width=14)
        table.add_column("Query Similarity", style="green", width=14)
        table.add_column("Snippet", style="dim")

        for res in results:
            meta = res["metadata"]
            table.add_row(
                str(meta.get("year", "N/A")),
                meta.get("title", "Unknown"),
                f"{meta.get('relevance_score', 0)}/10",
                f"{res.get('similarity', 0)}/10",
                res.get("content_snippet", "")
            )

        console.print(table)

if __name__ == "__main__":
    main()