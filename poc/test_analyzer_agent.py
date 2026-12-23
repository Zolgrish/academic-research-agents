import sys
from pathlib import Path

# ===== DEBUG SECTION =====
print("="*60)
print("🔍 DEBUG: Checking environment...")
print("="*60)

# Add project root vào sys.path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))
print(f"✅ Project root: {project_root}")
print(f"✅ Python executable: {sys.executable}")

# Test imports
print("\n📦 Testing imports...")
try:
    from rich import print as rprint
    rprint("[green]✅ rich imported[/green]")
except Exception as e:
    print(f"❌ rich failed: {e}")
    sys.exit(1)

try:
    from src.utils.llm_config import primary_llm
    rprint("[green]✅ llm_config imported[/green]")
except Exception as e:
    rprint(f"[red]❌ llm_config failed: {e}[/red]")
    import traceback
    traceback.print_exc()
    sys.exit(1)

try:
    from src.models.paper_analysis import PaperAnalysis, EXAMPLE_ANALYSIS
    rprint("[green]✅ paper_analysis imported[/green]")
except Exception as e:
    rprint(f"[red]❌ paper_analysis failed: {e}[/red]")
    import traceback
    traceback.print_exc()
    sys.exit(1)

try:
    from src.graph.nodes import analyze_with_retry, extract_metadata
    rprint("[green]✅ analyze_with_retry imported[/green]")
except Exception as e:
    rprint(f"[red]❌ analyze_with_retry failed: {e}[/red]")
    import traceback
    traceback.print_exc()
    sys.exit(1)

rprint("\n[bold green]✨ All imports successful![/bold green]\n")
# ===== END DEBUG =====

import json

def main():
    rprint("[bold cyan]🧪 Analyzer Agent Test[/bold cyan]")
    rprint("Testing structured extraction from RAG paper\n")
    
    # Path to the RAG paper
    markdown_path = "data/markdown/2005.11401_8ead8de4.md"
    
    if not Path(markdown_path).exists():
        rprint(f"[red]❌ File not found: {markdown_path}[/red]")
        rprint("[yellow]Please run Parser Agent first[/yellow]")
        return
    
    rprint(f"[green]✅ Found paper: {markdown_path}[/green]\n")
    
    rprint("[bold]🚀 Starting Analyzer Agent...[/bold]")
    rprint("[yellow]This may take 2-3 minutes...[/yellow]\n")

    try:
        metadata = extract_metadata(Path(markdown_path).read_text(encoding="utf-8"), filename=Path(markdown_path).name)
        metadata["authors"] = metadata["authors"] or ["Unknown Author"]
        analysis = PaperAnalysis.model_validate(
            analyze_with_retry(markdown_path, "Retrieval-Augmented Generation", metadata)
        )

        rprint("\n" + "="*60)
        rprint("[bold green]✅ ANALYSIS COMPLETE[/bold green]")
        rprint("="*60 + "\n")

        # Save to JSON
        output_path = Path("data/chunks/rag_analysis.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(analysis.model_dump(), indent=2, ensure_ascii=False),
            encoding='utf-8'
        )
        rprint(f"[green]💾 Saved: {output_path}[/green]\n")
        
        # Display results
        from rich.panel import Panel
        rprint(Panel(
            f"[bold]Title:[/bold] {analysis.metadata.title}\n"
            f"[bold]Authors:[/bold] {', '.join(analysis.metadata.authors[:3])}\n"
            f"[bold]Year:[/bold] {analysis.metadata.year}",
            title="[cyan]📄 Metadata[/cyan]",
            border_style="cyan"
        ))
        
        rprint("\n[bold green]🎉 Test completed successfully![/bold green]")
    except Exception as e:
        rprint(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
    
if __name__ == "__main__":
    main()