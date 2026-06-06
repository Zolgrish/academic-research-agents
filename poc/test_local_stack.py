from crewai import Agent, Task, Crew
from src.tools.duckduckgo_tool import ddg_search
from src.utils.llm_config import primary_llm
from rich import print

# 1. Tạo Agent với local LLM
researcher = Agent(
    role="Research Assistant",
    goal="Find 3 key papers about a topic",
    backstory="Expert academic researcher with 15 years of experience.",
    tools=[ddg_search],
    llm=primary_llm,
    verbose=True,
)

# 2. Tạo Task
task = Task(
    description="""Find 3 important papers about "Retrieval-Augmented Generation".
    For each paper, provide:
    - Title
    - Authors (first 3)
    - Year
    - Why it's important (1 sentence)
    
    Format as a numbered list.""",
    expected_output="Numbered list with 3 papers",
    agent=researcher,
)

# 3. Chạy
crew = Crew(agents=[researcher], tasks=[task], verbose=True)
result = crew.kickoff()

print("\n" + "="*50)
print("[bold green]FINAL RESULT:[/]")
print("="*50)
print(result)