import sys
from pathlib import Path

# Add project root vào sys.path (FIX LỖI IMPORT)
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from crewai import Task, Crew
from src.agents.search_agent import search_agent
from rich import print

def main():
    print("[bold cyan]🚀 Starting Search Agent test with Qwen3.5:9b...[/]\n")
    
    # Tạo Task
    task = Task(
        description="""Search for 3 recent and important papers about "Retrieval-Augmented Generation".
        For each paper, provide:
        1. Title
        2. URL (preferably arxiv.org or official source)
        3. Why it's important (1 sentence)
        
        Format as a numbered list.""",
        expected_output="Numbered list with 3 papers including title, URL, and importance",
        agent=search_agent,
    )
    
    # Chạy Crew
    crew = Crew(
        agents=[search_agent],
        tasks=[task],
        verbose=True,
    )
    
    result = crew.kickoff()
    
    print("\n" + "="*60)
    print("[bold green]✅ FINAL RESULT:[/]")
    print("="*60)
    print(result)

if __name__ == "__main__":
    main()