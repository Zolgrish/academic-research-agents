from crewai import Agent
from src.utils.llm_config import primary_llm  # ← Import tuyệt đối
from src.tools.duckduckgo_tool import ddg_search, ddg_scholar_search

def create_search_agent():
    """Factory function để tạo Search Agent"""
    return Agent(
        role="Academic Search Specialist",
        goal="Find the most relevant papers for a given research topic",
        backstory="""You are an expert in finding academic literature. 
        You know how to craft precise search queries and evaluate paper relevance.
        You always prioritize papers from arXiv, Semantic Scholar, and Google Scholar.
        You return structured information with titles, URLs, and brief descriptions.""",
        tools=[ddg_search, ddg_scholar_search],
        llm=primary_llm,
        verbose=True,
        allow_delegation=False,
        max_iter=5,
    )

# Export agent instance (singleton pattern)
search_agent = create_search_agent()