# API Comparison

## 1. Purpose of This Document

This project combines multiple external and local services to support academic research workflows such as paper search, PDF parsing, paper analysis, literature review generation, and semantic retrieval.

This document compares the main APIs and service layers used in the system, explains why each one was selected, and summarizes the trade-offs between alternatives.

---

## 2. APIs and Services Used in the Project

The project currently relies on the following services:

- **DuckDuckGo Search API via `ddgs`**
- **arXiv**
- **Semantic Scholar**
- **Ollama**
- **Groq**
- **ChromaDB**
- **Streamlit** (UI layer, not a data API, but part of the system interface)

---

## 3. Comparison Criteria

The APIs are compared using these criteria:

- **Cost**: Free vs paid usage
- **Accessibility**: Ease of setup and usage
- **Coverage**: Breadth of academic content
- **Metadata quality**: Availability of title, authors, abstract, year, venue, etc.
- **Reliability**: Stability of response and consistency of output
- **Rate limits**: Practical usage constraints
- **Best use in this project**: Where the API fits in the workflow

---

## 4. Search and Paper Discovery APIs

### 4.1 DuckDuckGo (`ddgs`)

**Role in the project:**  
Used as a free web search layer to discover paper URLs and related academic pages.

**Strengths:**

- Free and does not require an API key
- Quick to integrate
- Good for broad search queries
- Useful as a fallback when a dedicated academic API fails

**Weaknesses:**

- Search results are not strictly academic
- Metadata quality is inconsistent
- URLs may point to non-paper pages
- Ranking is not optimized for scholarly relevance

**Best use in this project:**

- First-pass discovery of candidate papers
- Scholar-oriented search using `site:arxiv.org`, `site:semanticscholar.org`, etc.
- Fallback search when dedicated APIs are unavailable

**Project decision:**  
DuckDuckGo is used because it is easy to access and has no API key requirement, making it useful for a low-friction search layer.

---

### 4.2 arXiv API

**Role in the project:**  
Used for academic paper discovery, metadata retrieval, and PDF download from arXiv-hosted papers.

**Strengths:**

- Free and public
- Very strong for machine learning, NLP, and computer science papers
- Reliable PDF URLs
- Good metadata consistency
- Ideal for research papers published as preprints

**Weaknesses:**

- Limited to arXiv-hosted content
- No journal citation graph like some richer academic databases
- Not suitable for all domains
- Metadata is useful but not as rich as Semantic Scholar in some cases

**Best use in this project:**

- Primary source for downloadable research papers
- High-confidence retrieval of paper metadata and PDFs
- Main target for the pipeline when direct PDF access is needed

**Project decision:**  
arXiv is one of the most important sources in the system because the pipeline is designed around paper download and parsing, and arXiv provides stable access to PDF files.

---

### 4.3 Semantic Scholar API

**Role in the project:**  
Used as an academic search and enrichment source.

**Strengths:**

- Rich academic metadata
- Often provides citation counts, references, and related papers
- Better academic ranking than general web search
- Strong for literature review and paper comparison tasks

**Weaknesses:**

- May require an API key for better usage limits
- Rate limits can affect large-scale retrieval
- Availability and depth of metadata may vary by paper
- Not all papers are covered equally

**Best use in this project:**

- Enriching paper metadata
- Literature review support
- Finding related works and citations
- Ranking papers by academic relevance

**Project decision:**  
Semantic Scholar is a strong complement to arXiv because it provides richer research context rather than only PDF access.

---

## 5. LLM and Generation APIs

### 5.1 Ollama

**Role in the project:**  
Used as the main local LLM backend for analysis and search-related generation.

**Strengths:**

- Local and private
- No external token cost
- Easy to control model selection
- Good for repeatable experiments
- Works well for embedding and generation in offline workflows

**Weaknesses:**

- Requires local installation
- Performance depends on machine hardware
- Large models can be slow on weaker systems
- Memory/VRAM usage can be high

**Best use in this project:**

- Paper analysis
- Search query rewriting
- Structured extraction
- Local embeddings via `nomic-embed-text`

**Project decision:**  
Ollama is used as the primary backend because the project benefits from local inference, privacy, and lower operating cost.

---

### 5.2 Groq API

**Role in the project:**  
Used as a faster cloud-backed generation layer, mainly for synthesis or backup behavior.

**Strengths:**

- Very fast inference
- Useful when local models are too slow
- Good fallback when Ollama is unavailable
- Strong performance for generation-heavy tasks

**Weaknesses:**

- Requires API key
- Depends on external service availability
- Not fully local/private
- Cost and rate limits depend on plan and usage

**Best use in this project:**

- Literature review synthesis
- Backup generation for long responses
- Performance-sensitive tasks

**Project decision:**  
Groq is included as a complementary service to improve response speed when the system needs a stronger or faster generation model than the local setup can provide.

---

## 6. Retrieval and Knowledge Storage Layer

### 6.1 ChromaDB

**Role in the project:**  
Used as the local vector database for storing paper analyses and enabling semantic retrieval.

**Strengths:**

- Local persistence
- Simple integration with embeddings
- Good for RAG workflows
- Supports semantic search over analyzed papers
- Works well with Ollama embeddings

**Weaknesses:**

- Not a full relational database
- Requires careful persistence management
- Can be sensitive to file locking on Windows
- Database cleanup may be needed during development

**Best use in this project:**

- Storing analyzed paper summaries
- Semantic retrieval for literature review
- RAG question answering over the knowledge base

**Project decision:**  
ChromaDB is a natural fit because the project needs a lightweight local vector store rather than a heavy external database.

---

## 7. High-Level Comparison Table

| API / Service | Type | Free | Requires Key | Main Role | Strength | Limitation |
|---|---|---:|---:|---|---|---|
| DuckDuckGo (`ddgs`) | Web search | Yes | No | Broad paper discovery | Easy to use | Unstructured results |
| arXiv | Academic repository | Yes | No | Paper download and metadata | Reliable PDFs | Limited to arXiv content |
| Semantic Scholar | Academic API | Mostly | Sometimes | Enrichment and ranking | Rich metadata | Rate limits / key limits |
| Ollama | Local LLM | Yes | No | Analysis and generation | Private and local | Hardware dependent |
| Groq | Cloud LLM | No / limited | Yes | Fast synthesis | Very fast | External dependency |
| ChromaDB | Vector DB | Yes | No | Semantic retrieval | Good for RAG | Not a relational DB |

---

## 8. Why This Stack Was Chosen

The project is not built around a single API. Instead, it uses a layered design:

1. **DuckDuckGo** for broad discovery  
2. **arXiv / Semantic Scholar** for academic grounding  
3. **Ollama / Groq** for language reasoning and synthesis  
4. **ChromaDB** for persistent memory and RAG

This combination provides a good balance between:

- cost
- flexibility
- academic coverage
- local privacy
- output quality

In particular:

- **arXiv** is the most reliable source for direct PDF access
- **Semantic Scholar** provides richer academic context
- **Ollama** keeps the system local and reproducible
- **Groq** improves speed when needed
- **ChromaDB** enables long-term memory across sessions

---

## 9. Recommended Usage Strategy

### Preferred flow
- Use **DuckDuckGo** to discover candidate papers
- Validate with **arXiv** or **Semantic Scholar**
- Download papers from **arXiv**
- Parse and analyze with **Ollama**
- Use **Groq** as a fast backup for long synthesis tasks
- Store outputs in **ChromaDB**

### Fallback flow
- If search APIs fail, retry through broad DuckDuckGo queries
- If local LLM is unavailable, switch to Groq
- If one PDF parser fails, use the fallback parser
- If the knowledge base becomes corrupted, reset and rebuild it

---

## 10. Limitations of the Current API Design

The current design is practical, but there are still trade-offs:

- Search output depends heavily on query quality
- Some paper URLs may be noisy or incomplete
- Metadata extraction is not always perfect
- Local model performance depends on hardware
- External APIs may change their limits or behavior
- ChromaDB persistence can require manual cleanup during development

---

## 11. Conclusion

The project uses a **hybrid API architecture** rather than depending on a single provider.

- **DuckDuckGo** makes paper discovery easy and free.
- **arXiv** provides stable paper access and reliable PDFs.
- **Semantic Scholar** adds academic depth.
- **Ollama** supports private local inference.
- **Groq** provides a fast cloud fallback.
- **ChromaDB** enables semantic memory and RAG.

This architecture is well-suited for an academic research assistant because it balances **cost, flexibility, and quality** while keeping the pipeline modular and extensible.
