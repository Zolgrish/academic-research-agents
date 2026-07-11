from pydantic import BaseModel, Field
from typing import List, Literal

class PaperMetadata(BaseModel):
    title: str = Field(..., description="Full title of the paper")
    authors: List[str] = Field(
        ..., 
        description=(
            "List of actual human author names (e.g., ['Shailja Gupta', 'Rajesh Ranjan']). "
            "CRITICAL: NEVER extract arXiv subject categories (such as 'Information Retrieval', 'Computer Science'), "
            "institutions, or departments as author names."
        )
    )
    year: int = Field(..., description="Publication year")
    venue: str = Field(..., description="Conference/journal name")

class ResearchProblem(BaseModel):
    problem_statement: str = Field(..., min_length=30, max_length=800)
    motivation: str = Field(..., min_length=20, max_length=500)

class Methodology(BaseModel):
    core_method: str = Field(..., max_length=200)
    key_components: List[str] = Field(..., min_items=1, max_items=15)
    technical_details: str = Field(..., min_length=50, max_length=1000)

class ExperimentalSetup(BaseModel):
    datasets: List[str] = Field(
        default_factory=list, 
        description="Dành cho bài Research: Các tập dữ liệu được dùng thí nghiệm. Dành cho bài Survey: Danh sách các bộ dữ liệu/benchmarks phổ biến được bài viết liệt kê hoặc đánh giá."
    )
    evaluation_metrics: List[str] = Field(
        default_factory=list, 
        description="Các chỉ số đánh giá được sử dụng hoặc được thảo luận nhiều trong bài báo."
    )

class KeyFindings(BaseModel):
    main_results: str = Field(..., min_length=30, max_length=1000)
    conclusions: str = Field(..., min_length=30, max_length=1000)

class CriticalAnalysis(BaseModel):
    strengths: List[str] = Field(..., min_items=1, max_items=8)
    limitations: List[str] = Field(..., min_items=1, max_items=8)
    potential_applications: List[str] = Field(..., min_items=1, max_items=8)

class PaperAnalysis(BaseModel):
    paper_type: Literal["research", "survey"] = Field(
        default="research",
        description="Type of paper: research or survey"
    )

    metadata: PaperMetadata
    research_problem: ResearchProblem
    methodology: Methodology
    experimental_setup: ExperimentalSetup
    key_findings: KeyFindings
    critical_analysis: CriticalAnalysis

    relevance_score: int = Field(..., ge=1, le=10)
    novelty_score: int = Field(..., ge=1, le=10)
    one_sentence_summary: str = Field(..., max_length=300)

    citation_key: str = Field(
        ...,
        description="Citation key for references (e.g. 'lewis2020rag', 'gao2024survey')",
        pattern=r"^[a-zA-Z]+\d{4}[a-zA-Z0-9]*$"
    )