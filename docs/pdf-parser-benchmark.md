# PDF Parser Benchmark

## 1. Purpose

This document describes the benchmark used to compare PDF parsing approaches in the project.

The goal is to evaluate how well each parser converts academic PDFs into Markdown while balancing:

- parsing quality
- formula and table preservation
- layout handling
- speed
- robustness across different PDF types

The benchmark is intended for academic papers such as:
- two-column conference papers
- papers with equations
- papers with tables and figures
- scanned or difficult layouts

---

## 2. Parsers Compared

The project currently uses the following parsers:

### 2.1 Marker
Marker is the primary high-quality parser.

**Role in the project**
- first-choice parser
- used when layout fidelity is important
- preferred for academic papers with equations and tables

**Strengths**
- better structural understanding of PDF layout
- stronger handling of multi-column documents
- better Markdown output quality for complex papers

**Weaknesses**
- heavier dependency
- typically slower than lightweight parsers
- may require GPU for best performance

---

### 2.2 PyMuPDF4LLM
PyMuPDF4LLM is the fallback parser.

**Role in the project**
- fallback when Marker fails
- used for faster and more reliable CPU parsing

**Strengths**
- lightweight
- easy to run on CPU
- strong fallback option
- usually fast enough for batch parsing

**Weaknesses**
- Markdown structure may be less faithful than Marker
- formula and table recovery may be weaker
- layout reconstruction is not as strong as Marker

---

### 2.3 PyPDF
PyPDF is used as a baseline parser in the proof-of-concept tests.

**Role in the project**
- baseline comparison only
- not the preferred production parser

**Strengths**
- very simple
- easy to install
- useful for rough text extraction

**Weaknesses**
- weak layout awareness
- poor handling of complex academic PDFs
- not suitable as the main parser for this project

---

## 3. Benchmark Goals

The benchmark measures whether a parser can:

1. extract the paper text correctly
2. preserve section structure
3. handle equations and symbols
4. retain table content reasonably well
5. avoid losing important paragraphs
6. run in acceptable time
7. recover gracefully when the PDF is difficult

---

## 4. Evaluation Criteria

Each parser should be evaluated using the following criteria.

### 4.1 Parsing quality
How clean and readable the Markdown output is.

### 4.2 Layout fidelity
How well the parser preserves:
- headings
- paragraphs
- bullet lists
- multi-column structure
- table boundaries

### 4.3 Formula handling
How well the parser retains:
- equations
- inline math
- displayed math
- LaTeX-like symbols

### 4.4 Table handling
How well tables are extracted and represented.

### 4.5 Speed
How long it takes to parse one PDF.

### 4.6 Robustness
Whether the parser works across different PDF formats without failing.

### 4.7 Output usefulness for downstream agents
How suitable the parsed Markdown is for:
- paper analysis
- summarization
- literature review generation
- retrieval and indexing

---

## 5. Test Environment

The benchmark should be run in a fixed environment so results are comparable.

### Example environment
- Python 3.11+
- Windows 11 / Linux
- GPU available for Marker if possible
- CPU fallback available for PyMuPDF4LLM
- Stable internet connection only if downloading sample papers
- Same input PDF files for every parser

### Important note
Marker performance can vary significantly depending on whether CUDA is available.

---

## 6. Recommended Test Dataset

Use a small but diverse set of papers:

- **Paper A:** single paper with two-column layout
- **Paper B:** paper with many equations
- **Paper C:** paper with tables
- **Paper D:** scanned or image-heavy PDF
- **Paper E:** clean text-based PDF

A benchmark becomes much more meaningful when one parser is tested on several layouts instead of only one file.

---

## 7. Measurement Procedure

### Step 1: Select the input PDF
Use the same PDF path for all parsers.

### Step 2: Run each parser independently
Measure:

- execution time
- output length
- failure or success
- quality of extracted Markdown

### Step 3: Save outputs
Store parser output in separate files such as:

- `marker_output.md`
- `pymupdf4llm_output.md`
- `pypdf_output.txt`

### Step 4: Compare results manually
Inspect:
- headings
- paragraph flow
- equations
- table formatting
- missing content

### Step 5: Record observations
Document both objective metrics and subjective quality notes.

---

## 8. Benchmark Scoring Model

A simple scoring approach can be used.

| Criterion | Weight |
|---|---:|
| Parsing quality | 30% |
| Layout fidelity | 20% |
| Formula handling | 15% |
| Table handling | 15% |
| Speed | 10% |
| Robustness | 10% |

### Interpretation
- **Marker** should score highest on quality.
- **PyMuPDF4LLM** should score high on robustness and speed.
- **PyPDF** should score lowest overall but can serve as a useful baseline.

---

## 9. Test Script Reference

The comparison script is no longer in the repository; it is in the git history as `poc/test_pdf_parsers.py`.

It compared:

- Marker
- PyMuPDF4LLM
- PyPDF

It measured parsing duration and printed the first part of each extracted result.

---

## 10. Expected Behavior by Parser

### Marker
Expected to produce:
- better Markdown structure
- more readable section hierarchy
- improved equation and table preservation

### PyMuPDF4LLM
Expected to produce:
- fast and stable output
- acceptable Markdown quality
- a good fallback when Marker fails

### PyPDF
Expected to produce:
- rough text extraction
- limited structure
- weaker academic document handling

---

## 11. Example Result Table

Use this table after running the benchmark.

| PDF Sample | Parser | Time (s) | Output Length | Quality Notes | Pass / Fail |
|---|---|---:|---:|---|---|
| Paper A | Marker |  |  |  |  |
| Paper A | PyMuPDF4LLM |  |  |  |  |
| Paper A | PyPDF |  |  |  |  |
| Paper B | Marker |  |  |  |  |
| Paper B | PyMuPDF4LLM |  |  |  |  |
| Paper B | PyPDF |  |  |  |  |

---

## 12. Recommended Interpretation

### Use Marker when:
- layout fidelity matters
- the paper has equations or tables
- quality is more important than speed

### Use PyMuPDF4LLM when:
- Marker fails
- you want a lightweight CPU-safe fallback
- fast batch parsing is needed

### Use PyPDF when:
- you only need a very rough baseline
- you are debugging extraction behavior
- you want a simple comparison reference

---

## 13. Current Project Parsing Strategy

The production parser in the project follows this logic:

1. try Marker first
2. fall back to PyMuPDF4LLM
3. save the result as Markdown
4. reuse the parsed Markdown for analysis and synthesis agents

This strategy gives the project both:
- high-quality parsing when possible
- reliable fallback when the document is difficult

---

## 14. Observations for This Project

Based on the current design, the parser layer is optimized for academic research workflows rather than generic PDF reading.

That means the best parser is not just the one that extracts the most text, but the one that preserves the structure needed by downstream agents.

For this reason:

- **Marker** is the preferred parser for final output quality
- **PyMuPDF4LLM** is the practical fallback
- **PyPDF** is only useful as a baseline comparison

---

## 15. Conclusion

The benchmark shows that PDF parsing in this project should be judged by more than raw speed.

A good academic parser must preserve document structure, formulas, tables, and section hierarchy so that later agents can analyze the paper correctly.

The final design choice in this repository is therefore:

- **Marker first**
- **PyMuPDF4LLM fallback**
- **PyPDF baseline only for testing**

This gives the system a good balance between quality, reliability, and runtime stability.
