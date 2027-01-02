# Architecture

How the parts of Academic Research Agents fit together, and why they are built this way. For what the app does and how to run it, see the [README](../README.md).

## The parts

```mermaid
flowchart LR
    page[Web page<br>web/] -- HTTP and<br>live events --> api[API<br>src/api/]
    api --> graph1[Workflow<br>src/graph/]
    graph1 --> agents[Agents and tools<br>src/agents/, src/tools/]
    api --> log[(Event logs<br>data/runs/)]
    api --> db[(Library<br>data/chroma_db/)]
    graph1 --> db
```

| Part | Job |
| --- | --- |
| `web/` | The React page: start a run and follow it, ask questions, browse the library |
| `src/api/` | The FastAPI server: starts and stops runs, streams their events, answers questions, lists and deletes papers. It also serves the built page |
| `src/graph/` | The LangGraph workflow: one function per step, and the rules for what comes next |
| `src/agents/` | Three CrewAI agents: search, analyzer and synthesizer |
| `src/tools/` | DuckDuckGo search, PDF download and parsing, and picking the useful sections out of a paper |
| `src/models/` | The Pydantic schema that every paper analysis must fit |
| `src/utils/` | Which model does which job, and the ChromaDB library |

## One run, step by step

The steps share one state (`src/graph/state.py`). If search, reading or analysis ends with nothing usable, the run stops there as failed.

1. **Search.** The search agent looks for three papers. Only arXiv IDs that the search tool really returned are accepted, because models like to invent them. If there are too few, the topic is searched directly. Title, authors, year and venue come from each paper's arXiv page.
2. **Parse.** The PDFs are downloaded and turned into Markdown with Marker. If Marker fails, PyMuPDF4LLM is used. Text recognition runs only on PDFs that have almost no text in them. Papers that were parsed before are not parsed again.
3. **Analyze.** The analyzer fills in the schema for each paper. Code then checks its answer: names of datasets, baselines and metrics that do not appear in the paper are dropped, and the result tables are copied from the paper instead of being retold by the model. Each paper is saved to the library as soon as it is analyzed.
4. **Synthesize.** The synthesizer writes the review from the analyses. The reference list is added by code, from the arXiv details.
5. **Critique.** The critic is a single model call that compares the review with the same analyses. It returns a verdict, a score and the mistakes it found. Code also checks the improvements claimed in the review against the numbers in the source.
6. **Revise.** If there are mistakes, the synthesizer's model rewrites the review and the critic reads it again, up to two times. A revision that was cut off is refused, and the previous draft is kept.

A run ends in one of these ways:

| Outcome | Meaning |
| --- | --- |
| `approved` | The critic found no mistakes |
| `not_approved` | There were still mistakes after two revisions |
| `unverified` | The critic could not give a verdict |
| `revision_failed` | The revision could not be written, so the draft before it is shown |
| `failed` | A step ended with nothing usable |
| `stopped` | The user stopped it |
| `interrupted` | The server was shut down during the run |

## Which model does what

| Job | Model | If it fails |
| --- | --- | --- |
| Search | Qwen 2.5 14B on Ollama | |
| Analysis | Qwen 2.5 14B on Ollama | Qwen 3.8 27B on Groq, with a shorter version of the paper |
| Writing | GPT-OSS 120B on Groq | Qwen 2.5 14B on Ollama |
| Revising | GPT-OSS 120B on Groq | The previous draft is kept |
| Critique | Qwen 3.8 27B on Groq | The local model comments, and the review is marked as not verified |
| Questions | Qwen 2.5 14B on Ollama | |
| Embeddings | nomic-embed-text on Ollama, on the processor | |

Reading whole papers takes many tokens, so it runs on the local model, which has no quota. Writing and checking need a stronger model but fewer tokens, so they fit in Groq's free tier.

The local model may comment on a review but never approve it or ask for a revision. In a small test with two correct and two wrong reviews, it rejected all four.

Without a Groq key, the local model does every job, so a review is not reliably checked.

## Events instead of a progress bar

Each run is one file in `data/runs/`, with one JSON event per line: a step started, papers were found, a paper is done, a draft, a critique, the run finished. The API sends the same events to the page as server-sent events.

This one file covers several needs:

- A page that is reloaded or loses its connection asks for the events after the last one it saw.
- The list of past runs is read from the files.
- The online demo plays back exported copies of them (`src/api/export.py`).

Error details and tables copied from papers stay out of the events, because those can contain account details or copyrighted material.

## One graphics card

Marker and the local model do not fit in 12 GB of video memory together. The workflow unloads Ollama's model before parsing and frees Marker afterwards. The API has one lock for the card, so a run, a question and deleting the library never overlap. A second request gets the answer "busy" instead of waiting.

## Where data is kept

| Folder | Contents |
| --- | --- |
| `data/papers/` | Downloaded PDFs |
| `data/markdown/` | The text of each paper |
| `data/reports/` | One review per run |
| `data/runs/` | One event log per run |
| `data/chroma_db/` | The library: the analysis of each paper, searchable by meaning |

For a question, the library returns the closest papers, and papers named in the question come first. The local model answers from their analyses and cites them by number.

## Safety

The app has no login. The server listens only on `127.0.0.1`, refuses requests meant for other host names, and accepts changes only as JSON, which a web page from another site cannot send without permission.

## Limits

- Three papers per run, all from arXiv, found through a general web search.
- The critic compares the review with the analyses, not with the full papers. A mistake made during analysis can pass.
- One run at a time.
- Past runs are listed by reading every log, which is fine for a few hundred runs.
