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
    from crewai import Task, Crew
    rprint("[green]✅ crewai imported[/green]")
except Exception as e:
    print(f"❌ crewai failed: {e}")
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
    from src.agents.analyzer_agent import analyzer_agent
    rprint("[green]✅ analyzer_agent imported[/green]")
except Exception as e:
    rprint(f"[red]❌ analyzer_agent failed: {e}[/red]")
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
    
    # Create task
    task_description = f"""
Analyze the academic paper at: {markdown_path}

STEP 1: Use the "Read Paper Sections" tool to get the paper content.
STEP 2: Extract the required information based STRICTLY on the paper content.

CRITICAL OUTPUT RULES (MUST FOLLOW)

1. You MUST output ONLY a valid, raw JSON object.
2. DO NOT use markdown formatting or code blocks (NO `json ... ` blocks). Output raw JSON only.
3. DO NOT include any conversational text, greetings, explanations, comments, or any content outside the JSON object.
4. All JSON keys MUST be enclosed in double quotes (e.g., "title", not title).
5. If information is missing, use:

   * null for strings, numbers, or single values
   * [] for lists
     Do NOT hallucinate or invent information.
6. DO NOT include raw LaTeX math expressions in JSON values (e.g., display math, inline math, fractions, summations, integrals, or other mathematical notation).
7. When mathematical content is present, convert it into a plain-English description of its meaning or computation instead of preserving the original formula.
8. The final output must be a single valid JSON object and nothing else.


The JSON must strictly follow the PaperAnalysis schema provided in the system prompt.
"""

    task = Task(
        description=task_description,
        expected_output="A raw, valid JSON object matching the PaperAnalysis schema. No markdown blocks.",
        agent=analyzer_agent,
        output_pydantic=PaperAnalysis,
    )

    rprint("[bold]🚀 Starting Analyzer Agent...[/bold]")
    rprint("[yellow]This may take 2-3 minutes...[/yellow]\n")

    crew = Crew(
        agents=[analyzer_agent],
        tasks=[task],
        verbose=True,
    )

    try:
        result = crew.kickoff()
        
        rprint("\n" + "="*60)
        rprint("[bold green]✅ ANALYSIS COMPLETE[/bold green]")
        rprint("="*60 + "\n")
        
        if hasattr(result, 'pydantic') and result.pydantic:
            analysis = result.pydantic
            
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
        else:
            rprint("[yellow]⚠️ Result is not in Pydantic format[/yellow]")
            rprint(f"Raw result: {result}")
            
    except Exception as e:
        rprint(f"\n[red]❌ Error: {e}[/red]")
        import traceback
        traceback.print_exc()
    
if __name__ == "__main__":
    main()