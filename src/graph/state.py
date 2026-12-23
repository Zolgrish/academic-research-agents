from typing import TypedDict, List, Annotated, Optional
import operator

class ResearchState(TypedDict):
    # Input từ người dùng
    topic: str
    
    # Output của Search Agent
    search_results: Annotated[List[dict], operator.add]
    
    # Output của Parser Agent
    markdown_paths: Annotated[List[str], operator.add]
    
    # Output của Analyzer Agent (JSON đã được trích xuất)
    analyses: Annotated[List[dict], operator.add]

    literature_review: str
    report_path: str

    critique_result: Optional[dict] 
    retry_count: int
    
    # Trạng thái và lỗi (nếu có)
    status: str
    error_message: str