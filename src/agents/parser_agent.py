from crewai import Agent
from src.utils.llm_config import get_llm
from src.tools.pdf_parser_tool import download_pdf_tool, parse_pdf_tool

def create_parser_agent():
    return Agent(
        role="Academic Document Parser & Layout Specialist",
        goal="Download academic papers from URLs and convert them into clean, structured Markdown format, preserving mathematical formulas and tables.",
        backstory="""You are an expert in document layout analysis and academic literature processing. 
        You know how to handle complex PDFs with two-column layouts, LaTeX equations, and tables.
        Your workflow is strictly: 
        1. Download the PDF using the download tool.
        2. Pass the local file path to the parse tool to get high-quality Markdown.
        You always ensure the final Markdown is saved successfully for downstream agents to read.""",
        tools=[download_pdf_tool, parse_pdf_tool],
        llm=get_llm("primary"), # Dùng Qwen 3.5 9B
        verbose=True,
        allow_delegation=False,
        max_iter=5,
    )

# Export singleton
parser_agent = create_parser_agent()