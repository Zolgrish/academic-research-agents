# poc/test_parser_agent.py
"""
Test Parser Agent: Tự động tải và parse paper RAG kinh điển
"""
import sys
from pathlib import Path

# Add project root vào sys.path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from crewai import Task, Crew
from src.agents.parser_agent import parser_agent
from rich import print

def main():
    print("[bold cyan]🚀 Starting Parser Agent test...[/bold cyan]\n")
    
    # Lấy URL paper RAG kinh điển (Lewis et al., 2020)
    paper_url = "https://arxiv.org/pdf/2005.11401" 
    
    task = Task(
        description=f"""
        I need you to process the following academic paper:
        URL: {paper_url}
        
        Steps to perform:
        1. Download the PDF from the URL.
        2. Parse the downloaded PDF into Markdown format using the parse tool (it will automatically handle GPU/CPU fallback).
        3. Return the final path to the saved Markdown file and confirm the extraction was successful.
        """,
        expected_output="The local file path of the generated Markdown file and a brief confirmation.",
        agent=parser_agent,
    )
    
    crew = Crew(
        agents=[parser_agent],
        tasks=[task],
        verbose=True,
    )
    
    result = crew.kickoff()
    
    print("\n" + "="*60)
    print("[bold green]✅ PARSER AGENT FINAL RESULT:[/bold green]")
    print("="*60)
    print(result)

if __name__ == "__main__":
    main()