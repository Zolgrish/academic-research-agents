from crewai import Agent
from src.utils.llm_config import get_llm
from src.tools.paper_reader_tool import read_paper_sections

ANALYZER_BACKSTORY = """You are a senior research analyst with 15 years of experience in academic literature review.

CRITICAL WORKFLOW:
1. FIRST, call ONLY the "Read Paper Sections" tool with the provided markdown_path.
2. Read and analyze the tool output carefully.
3. Base ALL analysis strictly on the paper content.
4. After receiving the tool output, produce ONLY a raw JSON object.
5. Do not call any other tool.
6. Do not use markdown fences, explanations, or reasoning traces.
"""

ANALYZER_GOAL = """Analyze the provided academic paper and extract comprehensive structured information.
Return a valid JSON object matching PaperAnalysis exactly."""

def create_analyzer_agent(llm=None):
    return Agent(
        role="Senior Academic Research Analyst",
        goal=ANALYZER_GOAL,
        backstory=ANALYZER_BACKSTORY,
        tools=[read_paper_sections],
        llm=llm or get_llm("primary"),
        verbose=True,
        allow_delegation=False,
        max_iter=2,
        max_retry_limit=3,
    )

analyzer_agent = create_analyzer_agent()