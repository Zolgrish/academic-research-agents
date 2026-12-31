# Napkin Runbook

## Curation Rules
- Re-prioritize on every read.
- Keep recurring, high-value notes only.
- Max 10 items per category.
- Each item includes date + "Do instead".

## Execution & Validation (Highest Priority)
1. **[2026-12-24] Unit tests pass while the real pipeline is wrong**
   Do instead: run `python -m unittest discover tests`, then run the real graph with the working directory set to an empty temp folder. All `data/` paths are relative, so the user's `data/` stays untouched.
2. **[2026-12-24] A test hangs or takes minutes: the fake LLM was bypassed**
   Do instead: patch `Crew` on the `src.graph.nodes` module and never re-import `Crew` inside a function. Patch `duckduckgo_tool._search`, not `DDGS.text` (`DDGS` is a proxy, the patch has no effect).

3. **[2026-12-24] Opening ChromaDB changes its files, even when nothing is saved**
   Do instead: compare rows, not file hashes. In UI tests patch `kb.get_chroma_collection` around every `app.run()`, so the real `data/chroma_db` is never opened.
4. **[2026-12-31] `AppTest` passes while the page looks wrong**
   Do instead: open the UI in a browser with a fake `workflow.research_graph` and a copy of `data/chroma_db` as the working directory. Only there do collapsed `st.status` boxes (pass `expanded=True` on every `update`) and elements left over from the previous run (use a fixed `st.empty()` slot) show up.

## Domain Behavior Guardrails
1. **[2026-12-24] The local model ignores the topic after a CrewAI tool call**
   Do instead: put the paper text in the prompt and the rules after it. CrewAI adds "ignore all previous instructions" after the last tool call, and an off-topic paper then scores 9/10.
2. **[2026-12-24] The model invents arXiv IDs that belong to real but unrelated papers**
   Do instead: accept only IDs found in the search agent's `tools_results` (a new agent for every run); take titles, authors and years from the `arxiv.org/abs` page. The `export.arxiv.org` API often hangs.
3. **[2026-12-24] Ollama is slow when Marker still holds VRAM**
   Do instead: call `release_marker_vram()` before any Ollama call. Check `size_vram` in `/api/ps`: about 11 GB is right, about 7 GB means Marker was not freed. Other GPU programs (an Android emulator) also slow it down; check `offloaded N/49 layers` in Ollama's `server.log` before comparing timings.
4. **[2026-12-24] A Groq model name returns 404**
   Do instead: list the current models with the Groq API before blaming the code; free models are retired often. The free tier allows about 7000 tokens per minute, so the backup model gets at most 18000 characters of a paper. "Request too large" counts the expected answer too: shorten the prompt or set `max_tokens`. For `gpt-oss-120b`, `max_tokens` does not help: Groq adds 400 or 2400 tokens at random (measured 2026-12-25), so keep the prompt under 5500 tokens or resend it shorter.
5. **[2026-12-24] The local 14B model cannot fact-check a review that contains numbers**
   Do instead: keep the critic on Groq (`get_llm("critic")`) and let code work out the ranking in tables (`_column_ranges`). Before changing the critic prompt, try it on one review with known errors and one correct review. Keep its `max_tokens` at 900: Groq enforces the limit of 1000 output tokens per minute only now and then, so one accepted call proves nothing. One critic call costs about 4500 of 200000 tokens per day. On two correct and two wrong reviews, the local 14B model rejected all four without naming a real error, and `gpt-oss-20b` was unreliable too: the local fallback may only comment, never approve or trigger a revision.

## Shell & Command Reliability
1. **[2026-12-24] Marker import hangs forever on Windows**
   Do instead: make sure no thread is blocked in `input()`. CrewAI's first-run "view traces?" question does this; `CREWAI_TESTING=true` in `llm_config.py` turns it off.
2. **[2026-12-24] Every new connection to `localhost` costs 2 seconds**
   Do instead: use `127.0.0.1` for Ollama.
3. **[2026-12-24] A script that runs Marker without a main guard starts itself again**
   Do instead: put the code under `if __name__ == "__main__":`.
4. **[2026-12-24] Git Bash `sed -i` turns CRLF source files into LF**
   Do instead: edit with the Edit tool, or with Python opened with `newline=""`.
