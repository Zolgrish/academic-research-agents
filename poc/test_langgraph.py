from typing import TypedDict, Annotated
from operator import add
from langgraph.graph import StateGraph, END
from langchain_ollama import ChatOllama
from langchain_core.messages import HumanMessage

llm = ChatOllama(model="qwen3.5:9b")

class State(TypedDict):
    topic: str
    keywords: list
    summary: str

def generate_keywords(state: State):
    response = llm.invoke(
        f"Generate 5 search keywords for: {state['topic']}. Return as comma-separated list."
    )
    keywords = [k.strip() for k in response.content.split(",")]
    return {"keywords": keywords}

def write_summary(state: State):
    response = llm.invoke(
        f"Write a 2-sentence summary about {state['topic']} "
        f"focusing on: {', '.join(state['keywords'])}"
    )
    return {"summary": response.content}

# Build graph
graph = StateGraph(State)
graph.add_node("keywords", generate_keywords)
graph.add_node("summary", write_summary)
graph.set_entry_point("keywords")
graph.add_edge("keywords", "summary")
graph.add_edge("summary", END)

app = graph.compile()
result = app.invoke({"topic": "transformer architecture", "keywords": [], "summary": ""})
print(result)