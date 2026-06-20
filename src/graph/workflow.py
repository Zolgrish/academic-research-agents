# src/graph/workflow.py
from langgraph.graph import StateGraph, END
from src.graph.state import ResearchState
from src.graph.nodes import search_node, parse_node, analyze_node

# === CONDITIONAL ROUTING FUNCTIONS ===
def check_search_status(state: ResearchState) -> str:
    """Nếu Search fail hoặc không có paper nào -> Dừng"""
    if state.get("status") == "search_failed" or not state.get("search_results"):
        return "failed"
    return "success"

def check_parse_status(state: ResearchState) -> str:
    """Nếu Parse fail hoặc không có file MD nào -> Dừng"""
    if state.get("status") == "parse_failed" or not state.get("markdown_paths"):
        return "failed"
    return "success"

def build_research_graph():
    workflow = StateGraph(ResearchState)
    
    # 1. Add Nodes
    workflow.add_node("search", search_node)
    workflow.add_node("parse", parse_node)
    workflow.add_node("analyze", analyze_node)
    
    # 2. Entry Point
    workflow.set_entry_point("search")
    
    # 3. Conditional Edges (🔀 Rẽ nhánh thông minh)
    workflow.add_conditional_edges(
        "search",
        check_search_status,
        {"success": "parse", "failed": END}
    )
    
    workflow.add_conditional_edges(
        "parse",
        check_parse_status,
        {"success": "analyze", "failed": END}
    )
    
    workflow.add_edge("analyze", END)
    
    return workflow.compile()

# Export singleton
research_graph = build_research_graph()