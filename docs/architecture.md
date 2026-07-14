# Architecture

## 1. System Overview

**Academic Research Agents** is a modular multi-agent system for academic paper search, parsing, analysis, literature review synthesis, and semantic retrieval.

The architecture is organized around four major layers:

1. **User Interface Layer**  
   Streamlit application used to trigger research workflows and inspect outputs.

2. **Orchestration Layer**  
   LangGraph-based workflow that coordinates agents and routes state between nodes.

3. **Intelligence Layer**  
   Specialized agents responsible for search, parsing, analysis, synthesis, and critique.

4. **Storage and Retrieval Layer**  
   Local document storage, Markdown extraction, and ChromaDB vector persistence.

This layered design keeps the system extensible, testable, and easy to modify by separating user interaction, workflow control, reasoning, and persistence.

---

## 2. Architectural Goals

The project is designed to:

- automate the academic literature review workflow
- support multi-step reasoning over research papers
- minimize manual paper handling
- keep the system mostly local and reproducible
- allow fallback strategies when one service fails
- preserve previously analyzed papers for later semantic search

---

## 3. High-Level Components

## 3.1 Streamlit UI (`app.py`)

The Streamlit app is the entry point for interactive use.

### Responsibilities
- accept user queries or research topics
- trigger the paper search and analysis pipeline
- display parsed paper content and structured outputs
- render the synthesized literature review
- expose semantic search over the local knowledge base

### Why it exists
It provides a simple front end for non-technical users and allows fast manual testing during development.

---

## 3.2 Workflow Orchestration (`src/graph/`)

The orchestration layer is built with LangGraph.

### Main files
- `state.py` — defines the shared workflow state
- `nodes.py` — contains processing nodes
- `workflow.py` — builds the graph and defines transitions

### Responsibilities
- pass structured state between steps
- decide which agent or tool runs next
- support fallback and retry logic
- manage critique/revision loops

### Design benefit
Instead of a single monolithic script, the pipeline is broken into reusable nodes, which makes debugging and extension much easier.

---

## 3.3 Agent Layer (`src/agents/`)

The agent layer contains specialized roles.

### Search Agent
Finds candidate academic papers using web-based search and academic search strategies.

### Parser Agent
Downloads and parses PDFs into Markdown, using multiple extraction methods when needed.

### Analyzer Agent
Extracts structured information from each paper and converts it into a standardized schema.

### Synthesizer Agent
Combines multiple paper analyses into a coherent literature review.

### Critic Agent
Checks the generated synthesis for weak claims, missing support, or low-quality output, then triggers revision if needed.

### Architectural benefit
Each agent has one clear responsibility, which aligns with single-responsibility design and helps control prompt scope.

---

## 3.4 Tool Layer (`src/tools/`)

The tool layer contains external service wrappers and utility functions used by agents.

### Examples
- search utilities
- PDF reader and parser tools
- paper downloading helpers
- knowledge base interaction tools

### Responsibilities
- isolate external dependencies
- hide API and parsing details from agents
- make the system easier to test and swap implementations later

### Design benefit
If one tool implementation changes, the agent logic can often remain unchanged.

---

## 3.5 Data and Model Layer (`src/models/`)

This layer defines structured schemas for outputs such as paper analysis results.

### Responsibilities
- enforce output format consistency
- validate extracted information
- reduce downstream parsing errors

### Example
A paper analysis model can include:
- title
- authors
- abstract
- methods
- datasets
- results
- limitations
- relevance
- novelty

### Design benefit
Using schema validation makes the pipeline more reliable than passing free-form text between all steps.

---

## 3.6 Utility Layer (`src/utils/`)

This layer contains supporting services such as:

- LLM configuration
- embeddings setup
- knowledge base management
- environment-dependent helper functions

### Responsibilities
- centralize model selection
- configure local or remote LLM backends
- manage ChromaDB persistence
- keep environment setup code out of agents

---

## 4. End-to-End Data Flow

The system follows a multi-stage research pipeline.

### Step 1: User submits a topic
The user enters a topic in the Streamlit app.

### Step 2: Search
The search agent generates candidate paper queries and retrieves possible papers.

### Step 3: Selection
The workflow chooses relevant papers based on query quality, metadata, and paper availability.

### Step 4: Download and parse
The parser agent downloads PDFs and converts them into Markdown.

### Step 5: Structured analysis
The analyzer agent extracts structured research information from each parsed paper.

### Step 6: Synthesis
The synthesizer agent combines the analyses into a review draft.

### Step 7: Critique
The critic agent checks the draft for unsupported or weak statements.

### Step 8: Revision loop
If the critique detects issues, the workflow revises the synthesis.

### Step 9: Persistence
The final analysis is stored in ChromaDB for future semantic search and retrieval.

---

## 5. Workflow Architecture

The workflow is best understood as a state machine.

### Typical nodes
- `search_node`
- `parse_node`
- `analyze_node`
- `synthesize_node`
- `critique_node`
- `save_node`

### Transition logic
- Start with search
- Continue only when search results are available
- Parse only papers with valid download links
- Analyze only successfully parsed papers
- Synthesize only when enough analyses exist
- Critique every generated review
- Loop back to synthesis when critique requests revision
- End by saving the final result

### Architectural benefit
This design gives the pipeline control flow without hardcoding all logic into one function.

---

## 6. Storage Architecture

The project stores data in three main forms.

### 6.1 Raw PDFs
Downloaded papers are stored in `data/papers/`.

### 6.2 Parsed Markdown
Converted paper text is stored in `data/markdown/`.

### 6.3 Vector Database
Paper summaries and metadata are stored in `data/chroma_db/`.

### Why this matters
The system preserves both source documents and searchable representations, which makes it possible to inspect, reuse, and retrieve past work.

---

## 7. Knowledge Base Architecture

ChromaDB is used as a local semantic store.

### Stored content
The knowledge base can include:
- paper title
- authors
- abstract
- methods
- datasets
- findings
- strengths and limitations
- final analysis summary

### Retrieval purpose
This supports:
- semantic search over previously processed papers
- RAG-style question answering
- reuse of prior analyses across sessions

### Architectural benefit
The project behaves like a research memory system instead of a one-shot summarizer.

---

## 8. LLM and Backend Strategy

The project supports both local and external generation backends.

### Local backend: Ollama
Used for:
- analysis
- embeddings
- structured extraction
- offline or private operation

### Cloud backend: Groq
Used for:
- fast generation
- fallback behavior
- synthesis tasks when local models are slow

### Strategy
The project prefers local inference when possible and falls back to faster cloud generation when needed.

### Architectural benefit
This hybrid setup balances privacy, speed, and cost.

---

## 9. Parsing Strategy

PDF parsing is designed with fallback logic.

### Preferred path
1. Parse with Marker for higher-quality layout handling
2. Fall back to PyMuPDF4LLM if Marker fails

### Why this matters
Academic PDFs vary widely:
- single-column papers
- two-column papers
- figures and tables
- equations
- scanned or difficult layouts

The fallback strategy improves robustness across paper types.

---

## 10. Design Principles

The repo follows these architectural principles:

### Separation of concerns
UI, workflow, agents, tools, and storage are separated.

### Modularity
Each step is implemented as an independent component.

### Fallback-first resilience
The system includes backup paths for search, parsing, and generation.

### Schema-driven data exchange
Structured models reduce free-form errors.

### Local-first persistence
Important outputs are stored in local files and vector databases.

### Extensibility
New agents, tools, or retrieval sources can be added without rewriting the entire app.

---

## 11. Strengths of the Architecture

- clear multi-agent decomposition
- practical workflow control using LangGraph
- good fit for academic research automation
- supports both local and cloud inference
- includes persistent knowledge storage
- allows critique-and-revise generation
- can be extended with more search sources or analysis agents

---

## 12. Current Limitations

- search quality depends on query quality and source availability
- some APIs may change behavior or rate limits
- local model performance depends on machine hardware
- PDF parsing quality can vary by paper layout
- persistence may need cleanup during development
- the project would benefit from more unit tests and a stronger formal interface contract

---

## 13. Suggested Future Improvements

- add unit tests for each agent and tool
- formalize workflow state transitions more strictly
- add better metadata normalization for papers
- improve source ranking and deduplication
- add caching for repeated search and parse results
- introduce monitoring or logging dashboards
- document the full environment setup more explicitly

---

## 14. Conclusion

The architecture of **Academic Research Agents** is a practical and well-structured implementation of a research automation pipeline.

It combines:
- a user-facing Streamlit application
- a LangGraph workflow engine
- specialized research agents
- local and external LLM backends
- persistent semantic storage with ChromaDB

This makes the project suitable for academic literature review support, paper summarization, and research knowledge management.
