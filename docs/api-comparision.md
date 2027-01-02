# API Comparison

## 1. Purpose of This Document

This project combines multiple external and local services to support academic research workflows such as paper search, PDF parsing, paper analysis, literature review generation, and semantic retrieval.

This document compares the main APIs and service layers used in the system, explains why each one was selected, and summarizes the trade-offs between alternatives.

---

## 2. APIs and Services Used in the Project

The project currently relies on the following services:

- **DuckDuckGo Search API via `ddgs`**
- **arXiv**
- **Ollama**
- **Groq**
- **ChromaDB**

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

**Weaknesses:**

- Search results are not strictly academic
- Metadata quality is inconsistent
- URLs may point to non-paper pages
- Ranking is not optimized for scholarly relevance

**Best use in this project:**

- First-pass discovery of candidate papers
- Paper search limited to arXiv with `site:arxiv.org`
- Direct search for the topic when the search agent finds fewer than three papers

**Project decision:**  
DuckDuckGo is used because it is easy to access and has no API key requirement, making it useful for a low-friction search layer.

---

### 4.2 arXiv

**Role in the project:**  
The source of every paper. The app reads the details from the paper's page on `arxiv.org` and downloads its PDF. Papers are found through DuckDuckGo, not through arXiv.

**Strengths:**

- Free and public
- Very strong for machine learning, NLP, and computer science papers
- Reliable PDF URLs
- Title, authors and year are in the page itself, so no model has to guess them

**Weaknesses:**

- Limited to arXiv-hosted content
- No citation counts or related papers
- Not suitable for all domains

**Best use in this project:**

- Title, authors, year and venue of each paper
- PDF download
- Dropping papers whose ID does not exist

**Project decision:**  
arXiv is the only paper source because the pipeline needs the full text, and arXiv gives free access to the PDF of every paper. The app reads the normal paper page instead of the arXiv API (`export.arxiv.org`), because the API often hung for tens of seconds.

---

## 5. LLM and Generation APIs

### 5.1 Ollama

**Role in the project:**  
Runs the local models that search, analyze papers, answer questions and create embeddings.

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
Reading whole papers takes many tokens, so it runs on a local model, which has no quota and no cost per token.

---

### 5.2 Groq API

**Role in the project:**  
Runs the larger models that write the review (GPT-OSS 120B), check it (Qwen 3.8 27B) and revise it (GPT-OSS 120B).

**Strengths:**

- Gives access to models too large for a home graphics card
- Very fast inference
- The free tier is enough for this project

**Weaknesses:**

- Requires an API key
- The free tier has limits per minute and per day, so the critic sometimes has to wait
- Depends on an external service
- The paper notes and the drafts leave the computer

**Best use in this project:**

- Writing and revising the literature review
- Checking the review against the paper notes
- Backup for analysis when the local model fails, with a shorter version of the paper

**Project decision:**  
Groq writes and checks the review because these steps need a stronger model than the local one but fewer tokens than reading the papers. In a small test with two correct and two wrong reviews, the local model rejected all four, so it may comment on a review but never approve it. Without a Groq key the local model does every step, and the review is not reliably checked.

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
| Ollama | Local LLM | Yes | No | Search, analysis, questions | Private and local | Hardware dependent |
| Groq | Cloud LLM | Within limits | Yes | Writing and checking the review | Larger models | Limits per minute and per day |
| ChromaDB | Vector DB | Yes | No | Semantic retrieval | Good for RAG | Not a relational DB |

---

## 8. Why This Stack Was Chosen

The project is not built around a single API. Instead, it uses a layered design:

1. **DuckDuckGo** for broad discovery  
2. **arXiv** for academic grounding  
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
- **Ollama** keeps the system local and reproducible
- **Groq** gives access to stronger models for writing and checking
- **ChromaDB** enables long-term memory across sessions

---

## 9. Recommended Usage Strategy

### Preferred flow
- Use **DuckDuckGo** to discover candidate papers
- Read the details of each paper from its **arXiv** page
- Download papers from **arXiv**
- Parse and analyze with **Ollama**
- Write, check and revise the review with **Groq**
- Store outputs in **ChromaDB**

### Fallback flow
- If the search agent finds fewer than three papers, search DuckDuckGo for the topic directly
- If the local model fails to analyze a paper, use Groq
- If Groq cannot write the review, use the local model
- If Groq cannot check the review, mark it as not verified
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
- **Ollama** supports private local inference.
- **Groq** writes and checks the review with larger models.
- **ChromaDB** enables semantic memory and RAG.

This architecture is well-suited for an academic research assistant because it balances **cost, flexibility, and quality** while keeping the pipeline modular and extensible.
