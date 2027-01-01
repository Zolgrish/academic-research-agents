# Academic Research Agents

**Type a research topic. A team of AI agents finds papers on arXiv, reads them and writes a literature review. A second AI model then checks the review against the notes from those papers and sends mistakes back to be fixed.**

### [Open the live demo](https://zolgrish.github.io/academic-research-agents/)

It plays back real recorded runs in your browser. There is nothing to install.

![A recorded run drawn as a route map: three papers are found, read and analyzed, their lines merge into one review, and the critic sends the review back twice before approving it](docs/images/run.gif)

*A real run on "graph-based retrieval-augmented generation", sped up. It took 6 minutes 38 seconds. Each coloured line is one paper, and each dotted line is a draft the critic sent back.*

Python, LangGraph, CrewAI, FastAPI, ChromaDB, React and TypeScript. It runs on one home computer with free models.

## Why a second model checks the work

AI models write convincing text with wrong details in it. Here is what happened in the run above:

| Draft | Score | What the critic said |
| --- | --- | --- |
| First | 6/10, sent back | The draft said the full AGRAG model had the best accuracy, 0.513. The paper's own table has a higher value, 0.519, for a version with one part removed. |
| Second | 8/10, sent back | The number was fixed. The draft still named a "strongest competitor" that the paper's tables do not show. |
| Third | 10/10, approved | No problems left. |

When the critic cannot check a review, the app labels it "Not verified".

## What it looks like

**The review.** Every citation is a numbered marker in the colour of its paper. Click one to see that paper's notes beside the text.

![A finished review with coloured citation markers and a panel showing the notes for source 1](docs/images/review.png)

| Ask | Library |
| --- | --- |
| ![The Ask page: a question, its answer with citation markers, and the source beside it](docs/images/ask.png) | ![The Library page: a table of papers with year, type and novelty score, and the notes for one paper](docs/images/library.png) |
| Ask a question and get an answer from the papers the agents have read, with its sources. | Every paper the agents have read, with a filter and the notes they took. |

## How it works

```mermaid
%%{init: {"flowchart": {"rankSpacing": 30, "nodeSpacing": 25}}}%%
flowchart LR
    search[Find papers<br>on arXiv] --> read[Read<br>the PDFs]
    read --> analyze[Take<br>notes]
    analyze --> write[Write the<br>review]
    write --> critique{Check}
    critique -- mistakes --> write
    critique --> done([Approved])
    analyze --> library[(Library)]
    library --> ask([Ask])
```

A local model on the graphics card finds papers, takes the notes and answers questions. Larger models on Groq's free tier write, revise and check the review. Without a Groq key the local model does everything, and the review is marked "Not verified".

## Engineering highlights

- **The AI cannot invent a paper.** The app keeps only papers that the search tool really returned. Titles, authors and years are read from each paper's arXiv page, or from the PDF if that page cannot be read.
- **A page reload loses nothing.** Each run is written to an event log as it happens. The page replays the log and then follows it live.
- **Bad revisions are thrown away.** If a model's answer is cut off halfway, the app keeps the previous complete draft.
- **It works within free limits.** When Groq's per-minute limit is reached, the critic waits and tries again. The PDF reader and the local model take turns on one graphics card.
- **Tested without AI.** 150 automated tests (111 Python, 39 TypeScript) run without a model, a network connection or a graphics card.

| Part | Built with |
| --- | --- |
| Agents and workflow | LangGraph, CrewAI, Pydantic |
| Models | Qwen 2.5 14B on Ollama; GPT-OSS 120B and Qwen 3.8 27B on Groq |
| PDF reading | Marker, with PyMuPDF4LLM as a fallback |
| Search over stored papers | ChromaDB, nomic-embed-text |
| API | FastAPI, server-sent events |
| Web page | React, TypeScript, Vite, Tailwind CSS |

## Run the demo on your computer

This is the same demo as [the live one](https://zolgrish.github.io/academic-research-agents/). It needs only [Node.js](https://nodejs.org), with no graphics card, models or keys.

```bash
git clone https://github.com/Zolgrish/academic-research-agents.git
cd academic-research-agents/web
npm install
npm run build:demo
npm run preview:demo
```

Then open <http://localhost:4173>.

## Run it for real

You need [uv](https://docs.astral.sh/uv/), Node.js and [Ollama](https://ollama.com). An NVIDIA graphics card is strongly recommended; it was built and tested on one with 12 GB of memory.

1. In the project folder, install the Python packages and the two local models. Use `uv`, not `pip`: only `uv` picks the version of PyTorch that uses the graphics card.

   ```bash
   uv sync
   ollama pull qwen2.5:14b-instruct-q5_K_M
   ollama pull nomic-embed-text
   ```

2. Optional, but needed for checked reviews: create a file named `.env` with a free [Groq](https://console.groq.com) key. The notes and drafts are then sent to Groq.

   ```env
   GROQ_API_KEY=your_groq_api_key
   ```

   `OLLAMA_MODEL` and `OLLAMA_BASE_URL` can be set in the same file to use another local model or address.

3. Build the web page.

   ```bash
   cd web
   npm install
   npm run build
   cd ..
   ```

4. Start the app, then open <http://127.0.0.1:8000>.

   ```bash
   uv run python -m src.api.main
   ```

The app has no login, so it accepts connections only from your own computer. Papers, reviews and the library are saved in `data/`.

To run the tests:

```bash
uv run python -m unittest discover tests
cd web
npm test
```

## Limits

- Each run reads up to three papers, all from arXiv. It is a starting point for a literature review, not a complete one.
- The critic is an AI model too. An approved review can still be wrong, so check it against the papers before you cite it.

## Find your way around the code

| Folder | What is in it |
| --- | --- |
| [`src/graph`](src/graph) | The workflow: each step, and the loop between writing and checking |
| [`src/agents`](src/agents), [`src/tools`](src/tools) | The agents, and their search and PDF tools |
| [`src/api`](src/api) | The API and the event log |
| [`web`](web) | The web page and the recorded demo |
| [`tests`](tests) | The Python tests |
| [`docs`](docs) | [Architecture](docs/architecture.md), [PDF parser comparison](docs/pdf-parser-benchmark.md), [API comparison](docs/api-comparision.md) |

`app.py` is the first version of the interface, made with Streamlit. It still works: `uv run streamlit run app.py`.

## Author

Khoi Bui, [github.com/Zolgrish](https://github.com/Zolgrish)
