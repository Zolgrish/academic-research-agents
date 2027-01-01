import re
import chromadb
import gc
import shutil
from chromadb.utils.embedding_functions import OllamaEmbeddingFunction
from pathlib import Path
from rich import print

from src.utils.llm_config import OLLAMA_BASE

CHROMA_PERSIST_DIR = Path("data/chroma_db")
COLLECTION_NAME = "academic_papers"

class CpuOllamaEmbedding(OllamaEmbeddingFunction):
    """Tạo vector trên CPU: chạy trên GPU sẽ đẩy LLM ra, mỗi lần nạp lại mất khoảng 8 giây."""

    def __call__(self, input):
        return self._client.embed(model=self.model_name, input=input, options={"num_gpu": 0})["embeddings"]


def get_chroma_collection():
    """Khởi tạo ChromaDB Client và Collection"""
    ollama_ef = CpuOllamaEmbedding(
        url=f"{OLLAMA_BASE}/api/embeddings",
        model_name="nomic-embed-text",
    )

    client = chromadb.PersistentClient(path=str(CHROMA_PERSIST_DIR))

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=ollama_ef,
        metadata={"hnsw:space": "cosine"}
    )
    return collection

def _safe_id(text: str) -> str:
    text = text.lower().strip()
    return re.sub(r"[^a-z0-9]+", "_", text)


def save_paper_to_db(analysis: dict):
    collection = get_chroma_collection()

    metadata = analysis.get("metadata", {})

    paper_id = _safe_id(
        analysis.get("arxiv_id")  # citation_key như "wang2024" trùng giữa nhiều paper
        or metadata.get("title", "unknown")
    )

    def format_val(val):
        if val is None:
            return "N/A"

        if isinstance(val, str):
            text = val.strip()
            return text if text else "N/A"

        if isinstance(val, list):
            items = [str(v).strip() for v in val if str(v).strip()]
            return ", ".join(items) if items else "N/A"

        if isinstance(val, dict):
            lines = []
            for k, v in val.items():
                if v is None or v == "":
                    continue
                key = str(k).replace("_", " ").title()
                value = format_val(v) if isinstance(v, (list, dict)) else str(v).strip()
                if value and value != "N/A":
                    lines.append(f"- {key}: {value}")
            return "\n".join(lines) if lines else "N/A"

        text = str(val).strip()
        return text if text else "N/A"

    def safe_int(val, default=0):
        try:
            if val is None or val == "":
                return default
            return int(val)
        except (TypeError, ValueError):
            return default

    def safe_list(val):
        if isinstance(val, list):
            return val
        if val is None:
            return []
        if isinstance(val, str):
            text = val.strip()
            return [text] if text else []
        return [val]

    problem = analysis.get("research_problem", {})
    methodology = analysis.get("methodology", {})
    experiment = analysis.get("experimental_setup", {})
    findings = analysis.get("key_findings", {})
    critical = analysis.get("critical_analysis", {})

    document = f"""
Title:
{format_val(metadata.get("title"))}

Authors:
{format_val(metadata.get("authors", []))}

Venue:
{format_val(metadata.get("venue"))}

Year:
{format_val(metadata.get("year"))}

Paper Type:
{format_val(analysis.get("paper_type"))}

One Sentence Summary:
{format_val(analysis.get("one_sentence_summary"))}

Research Problem:
{format_val(problem.get("problem_statement"))}

Motivation:
{format_val(problem.get("motivation"))}

Core Method:
{format_val(methodology.get("core_method"))}

Key Components:
{format_val(methodology.get("key_components", []))}

Technical Details:
{format_val(methodology.get("technical_details"))}

Datasets:
{format_val(experiment.get("datasets", []))}

Evaluation Metrics:
{format_val(experiment.get("evaluation_metrics", []))}

Main Results:
{format_val(findings.get("main_results"))}

Conclusions:
{format_val(findings.get("conclusions"))}

Strengths:
{format_val(critical.get("strengths", []))}

Limitations:
{format_val(critical.get("limitations", []))}

Applications:
{format_val(critical.get("potential_applications", []))}
""".strip()

    db_metadata = {
        "title": str(metadata.get("title", ""))[:200],
        "year": safe_int(metadata.get("year"), 0),
        "venue": str(metadata.get("venue", ""))[:100],
        "authors": ", ".join(str(a) for a in safe_list(metadata.get("authors", []))[:3]),
        "paper_type": str(analysis.get("paper_type", ""))[:50],
        "relevance_score": safe_int(analysis.get("relevance_score"), 0),
        "novelty_score": safe_int(analysis.get("novelty_score"), 0),
        # Để ngoài document: bảng số làm lệch vector tìm kiếm
        "result_tables": str(analysis.get("result_tables") or ""),
    }

    collection.upsert(
        ids=[paper_id],
        documents=[document],
        metadatas=[db_metadata]
    )

    print(f"[green]✓ Saved {metadata.get('title', 'N/A')}[/green]")

def _name_scores(query: str, docs: list) -> list:
    """Điểm cho mỗi paper có đúng tên được hỏi (HotpotQA, RAG...); tên càng ít paper có thì điểm càng cao.

    So nghĩa bằng vector không phân biệt được tên dataset. Một từ là tên khi mọi paper đều viết nó
    với hai chữ hoa hoặc có cả chữ và số, nên người hỏi gõ chữ thường cũng được.
    """
    def words(text):
        return re.findall(r"[A-Za-z0-9]+", re.sub(r"(?<=[A-Z])s\b", "", text))  # LLMs -> LLM

    doc_words = [words(doc) for doc in docs]
    not_names = {w.lower() for ws in doc_words for w in ws if not re.search(r"[A-Z].*[A-Z]|[A-Za-z]\d|\d[A-Za-z]", w)}
    doc_words = [{w.lower() for w in ws} for ws in doc_words]

    matches = [[name in ws for ws in doc_words] for name in {w.lower() for w in words(query)} - not_names]
    # Tên gồm nhiều từ thường, như "Natural Questions"
    matches += [[phrase in doc for doc in docs] for phrase in re.findall(r"[A-Z]\w+(?: [A-Z]\w+)+", query)]
    return [sum(m[i] / sum(m) for m in matches if any(m)) for i in range(len(docs))]


def search_knowledge_base(query: str, top_k: int = 5):
    collection = get_chroma_collection()

    if collection.count() == 0:
        return []

    # shortcut: xếp hạng lại toàn bộ paper mỗi câu hỏi, kho vài nghìn paper thì nên dùng chỉ mục từ khóa
    results = collection.query(
        query_texts=[query],
        n_results=collection.count(),
        include=["documents", "metadatas", "distances"]
    )

    papers = []

    docs = results["documents"][0]
    metas = results["metadatas"][0]
    dists = results["distances"][0]

    for id_, doc, meta, dist, name_score in zip(results["ids"][0], docs, metas, dists, _name_scores(query, docs)):
        similarity = round(max(0.0, (1 - dist) * 10), 1)

        papers.append({
            "id": id_,
            "name_score": name_score,
            "similarity": similarity,
            "full_snippet": doc.replace("\n", " ").strip(),
            "metadata": meta
        })

    papers.sort(key=lambda x: (x["name_score"], x["similarity"]), reverse=True)
    return papers[:top_k]

def reset_knowledge_base():
    """Xóa toàn bộ Knowledge Base một cách an toàn trên Windows"""
    try:
        # 1. Kết nối và xóa collection hiện tại
        client = chromadb.PersistentClient(path=str(CHROMA_PERSIST_DIR))
        try:
            client.delete_collection(name=COLLECTION_NAME)
        except Exception:
            pass
        
        # 2. Ép thu gom rác để đóng các file handle SQLite
        gc.collect()
        
        # 3. Xóa thư mục vật lý
        if CHROMA_PERSIST_DIR.exists():
            shutil.rmtree(CHROMA_PERSIST_DIR, ignore_errors=True)
            
        return True, "Đã xóa Knowledge Base thành công!"
    except Exception as e:
        return False, f"Lỗi khi xóa: {str(e)}"

def rag_query(query: str, top_k: int = 3, on_text=lambda text: None) -> dict:
    """
    RAG Pipeline: Retrieve relevant papers → Generate answer with LLM

    on_text được gọi với phần câu trả lời đã có, mỗi khi model viết thêm chữ.
    
    Returns:
        dict: {
            "answer": str,           # Câu trả lời tổng hợp
            "sources": list,         # Danh sách papers đã dùng
            "confidence": float      # Độ tin cậy (dựa trên similarity score)
            "error": bool            # answer là câu báo lỗi, chi tiết ở terminal
        }
    """
    # Bước 1: Retrieve (Tìm papers liên quan)
    results = search_knowledge_base(query, top_k=top_k)
    
    if not results:
        return {
            "answer": "❌ The library is empty. Run a review first to add papers.",
            "sources": [],
            "confidence": 0.0,
            "error": True
        }
    
    # Bước 2: Build context từ các paper đã tìm thấy
    context = ""
    sources = []
    total_similarity = 0
    
    for i, res in enumerate(results, 1):
        meta = res['metadata']
        context += f"\n\n--- Paper [{i}] ---\n"
        context += f"Title: {meta.get('title', 'Unknown')}\n"
        context += f"Year: {meta.get('year', 'N/A')}\n"
        context += f"Authors: {meta.get('authors', 'N/A')}\n"
        context += f"Venue: {meta.get('venue', 'N/A')}\n"
        context += f"Content:\n{res['full_snippet']}\n"
        # Chỉ 3 paper đầu có bảng, nhiều hơn thì prompt dài quá num_ctx
        if i <= 3 and meta.get("result_tables"):
            context += f"Result Tables (copied from the paper):\n{meta['result_tables']}\n"
        
        sources.append({
            "number": i,
            "id": res.get("id"),
            "title": meta.get('title', 'Unknown'),
            "year": meta.get('year', 'N/A'),
            "authors": meta.get('authors', 'N/A'),
            "similarity": res['similarity']
        })
        total_similarity += res['similarity']
    
    # Bước 3: Generate (Dùng LLM tổng hợp câu trả lời)
    try:
        import litellm
        from src.utils.llm_config import get_llm
        llm = get_llm("primary")
        
        prompt = f"""You are a research assistant helping answer questions based on academic papers.

USER QUESTION:
{query}

RELEVANT PAPERS FROM KNOWLEDGE BASE:
{context}

YOUR TASK:
1. Read the relevant papers carefully.
2. Synthesize a comprehensive, accurate answer to the user's question.
3. Cite sources using [1], [2], [3] format corresponding to the paper numbers above.
4. If the papers don't contain enough information, state that clearly.
5. Be concise but thorough (3-5 paragraphs max).
6. Focus on factual information from the papers, do not hallucinate. Keep abbreviations as written; never guess what one stands for.

DO NOT add a "References" section at the end - sources will be displayed separately.

ANSWER:"""
        
        # llm.call của CrewAI chỉ trả về khi đã viết xong, nên gọi litellm với đúng tham số của nó
        try:
            params = llm._prepare_completion_params([{"role": "user", "content": prompt}])
            answer = ""
            for chunk in litellm.completion(**{**params, "stream": True}):
                if text := chunk.choices[0].delta.content:
                    answer += text
                    on_text(answer)
            answer = answer.strip()

        except Exception as llm_err:
            print(f"[red]❌ Lỗi khi gọi LLM: {llm_err}[/]")
            return {
                "answer": "❌ The language model did not answer. The terminal window has the details.",
                "sources": sources,
                "confidence": 0.0,
                "error": True
            }
        
        # === LỌC LẠI SOURCES CHỈ GIỮ LẠI NHỮNG PAPER ĐƯỢC AI TRÍCH DẪN TRONG CÂU TRẢ LỜI ===
        cited_numbers = set()
        # Tìm tất cả các dạng [1], [1, 2]... trong câu trả lời của AI
        for match in re.findall(r'\[(\d+(?:\s*,\s*\d+)*)\]', answer):
            cited_numbers.update(map(int, match.split(",")))
        
        # Chỉ giữ lại những paper có số thứ tự nằm trong cited_numbers
        filtered_sources = [src for src in sources if src['number'] in cited_numbers]
        
        # Fallback: Nếu AI quên không ghi trích dẫn, vẫn hiển thị tất cả để an toàn
        if not filtered_sources:
            filtered_sources = sources
            
        # Tính confidence trung bình
        confidence = total_similarity / len(results) if results else 0
        
        return {
            "answer": answer,
            "sources": filtered_sources,  # Trả về danh sách đã lọc
            "confidence": round(confidence, 2),
            "error": False
        }
        
    except Exception as e:
        print(f"[red]❌ Lỗi khi tạo câu trả lời: {e}[/]")
        return {
            "answer": "❌ The answer could not be written. The terminal window has the details.",
            "sources": sources,
            "confidence": 0.0,
            "error": True
        }