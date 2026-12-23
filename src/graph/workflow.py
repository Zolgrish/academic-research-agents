from langgraph.graph import StateGraph, END
from src.graph.state import ResearchState
from src.graph.nodes import (
    search_node,
    parse_node,
    analyze_node,
    synthesize_node,
    revise_node,
    critique_node,
    MAX_REVISIONS,  # app.py import lại từ đây
)

# === CONDITIONAL ROUTING FUNCTIONS ===
def check_search_status(state: ResearchState) -> str:
    if state.get("status") == "search_failed" or not state.get("search_results"):
        return "failed"
    return "success"

def check_parse_status(state: ResearchState) -> str:
    if state.get("status") == "parse_failed" or not state.get("markdown_paths"):
        return "failed"
    return "success"

def check_analyze_status(state: ResearchState) -> str:
    if state.get("status") == "analyze_failed" or not state.get("analyses"):
        return "failed"
    return "success"

def check_critique_status(state: ResearchState) -> str:
    """
    Quyết định có cần chuyển sang revision node để sửa review hay không.
    """
    # critique_node đã xét is_valid và số lượt còn lại
    if state.get("status") == "needs_revision":
        print("🔁 Critic phát hiện lỗi. Đang route sang Revision Node để sửa...")
        return "revise"

    return "end"


def check_revision_status(state: ResearchState) -> str:
    """Chỉ quay lại Critic khi revision thực sự thành công."""
    if state.get("status") == "revision_failed":
        return "failed"
    return "success"

def build_research_graph():
    workflow = StateGraph(ResearchState)

    workflow.add_node("search", search_node)
    workflow.add_node("parse", parse_node)
    workflow.add_node("analyze", analyze_node)
    workflow.add_node("synthesize", synthesize_node)
    workflow.add_node("revise", revise_node)
    workflow.add_node("critique", critique_node)

    workflow.set_entry_point("search")

    workflow.add_conditional_edges("search", check_search_status, {"success": "parse", "failed": END})
    workflow.add_conditional_edges("parse", check_parse_status, {"success": "analyze", "failed": END})
    workflow.add_conditional_edges("analyze", check_analyze_status, {"success": "synthesize", "failed": END})

    # Critique loop
    workflow.add_edge("synthesize", "critique")
    workflow.add_conditional_edges("critique", check_critique_status, {"revise": "revise", "end": END})
    workflow.add_conditional_edges("revise", check_revision_status, {"success": "critique", "failed": END})

    return workflow.compile()

research_graph = build_research_graph()
