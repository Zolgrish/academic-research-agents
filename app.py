import streamlit as st
import re
import sys
import os
import traceback
from pathlib import Path
from datetime import datetime

# Thêm path để import các module
sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from src.graph.workflow import research_graph, MAX_REVISIONS
from src.utils.llm_config import OLLAMA_MODEL
from src.utils.knowledge_base import rag_query, get_chroma_collection


def review_warning(state: dict) -> str:
    """Lý do chưa nên tin hẳn bài review; rỗng nếu Critic đã duyệt."""
    critique = state.get("critique_result") or {}
    if state.get("status") == "revision_failed":
        reason = "Không sửa được bài theo góp ý của Critic (lỗi chi tiết ở cửa sổ terminal). Đây là bản trước khi sửa."
    elif critique.get("is_valid") is None:
        reason = "Bài viết chưa được kiểm chứng."
    elif not critique["is_valid"]:
        reason = f"Critic vẫn chưa duyệt bài sau {MAX_REVISIONS} lần sửa (điểm {critique.get('score') or 'N/A'}/10)."
    else:
        return ""
    return f"{reason}\n\n**Góp ý của Critic:** {critique.get('feedback') or 'Không có'}"


# Tên từng bước và câu hiện ra khi bước đó đang chạy
STEPS = {
    "search": ("Tìm paper", "Đang tìm kiếm paper trên arXiv…"),
    "parse": ("Tải và đọc PDF", "Đang tải và parse PDF…"),
    "analyze": ("Phân tích nội dung", "Đang phân tích nội dung (bước lâu nhất)…"),
    "synthesize": ("Viết Literature Review", "Đang viết Literature Review…"),
    "critique": ("Phản biện", "Đang phản biện…"),
    "revise": ("Sửa theo phản biện", "Đang sửa Literature Review theo phản biện…"),
}
NEXT_NODE = {"search": "parse", "parse": "analyze", "analyze": "synthesize", "synthesize": "critique", "revise": "critique"}
AVATARS = {"user": ":material/person:", "assistant": ":material/school:"}


def checklist(done: list[str], current: str) -> str:
    """Các bước đã xong, bước đang chạy và các bước còn lại."""
    waiting, node = [], NEXT_NODE.get(current)
    while node:
        waiting.append(f":gray[:material/radio_button_unchecked: {STEPS[node][0]}]")
        node = NEXT_NODE.get(node)
    return "\n\n".join([*done, f":blue[:material/arrow_circle_right:] **{STEPS[current][1]}**", *waiting])


def step_result(node: str, data: dict) -> str:
    """Một dòng kết quả của bước vừa xong."""
    critique = data.get("critique_result") or {}
    detail = {
        "search": f"{len(data.get('search_results', []))} paper",
        "parse": f"{len(data.get('markdown_paths', []))} file",
        "analyze": f"{len(data.get('analyses', []))} paper",
        "synthesize": "xong bản nháp",
        "critique": f"{'đã duyệt' if critique.get('is_valid') else 'chưa duyệt'}, {score(critique.get('score')).lower()}",
        "revise": "xong",
    }[node]
    icon = ":orange[:material/rate_review:]" if node == "critique" and not critique.get("is_valid") else ":green[:material/check_circle:]"
    return f"{icon} {STEPS[node][0]}: {detail}"


def score(value) -> str:
    return f"{value}/10" if value else "Chưa chấm"


def show_message(message: dict, idx: int, latest: bool):
    """Vẽ một tin nhắn trong lịch sử của trang Nghiên cứu."""
    if message.get("error"):
        st.error(message["error"], icon=":material/error:")
        if message.get("details"):
            with st.expander("Chi tiết lỗi"):
                st.code(message["details"], language=None)
        return
    st.markdown(message["content"])
    if "literature_review" not in message:
        return
    review = message["literature_review"]
    # Chạy xong trang tự cuộn xuống cuối, nên cảnh báo và nút tải nằm sau bài; nhãn ở đầu bài cũng báo chưa duyệt
    label = "Literature Review" + (" (chưa được duyệt)" if message["warning"] else "")
    with st.expander(label, expanded=latest, icon=":material/article:"):
        # Hạ tiêu đề của bài xuống dưới tiêu đề trang; file tải về giữ nguyên
        st.markdown(re.sub(r"(?m)^(#{1,5}) ", r"#\1 ", review))
    if message["warning"]:
        st.warning(message["warning"], icon=":material/warning:")
    if message["papers"]:
        st.table(message["papers"], hide_index=True, border="horizontal")
    st.download_button(
        "Tải review (Markdown)",
        data=review,
        file_name=f"literature_review_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
        mime="text/markdown",
        key=f"download_review_{idx}",
        on_click="ignore",
        icon=":material/download:",
        type="primary" if latest else "secondary",
    )
    if message["files"]:
        with st.expander(f"File Markdown của các paper ({len(message['files'])})", icon=":material/folder_open:"):
            st.markdown("\n".join(f"- `{path}`" for path in message["files"]))


# ============================================================================
# CẤU HÌNH TRANG (màu và font nằm trong .streamlit/config.toml)
# ============================================================================
st.set_page_config(
    page_title="Academic Research Assistant",
    page_icon=":material/school:",
    layout="centered",
    initial_sidebar_state="auto",
    menu_items={
        'Get Help': 'https://github.com/Zolgrish/academic-research-agents',
        'Report a bug': 'https://github.com/Zolgrish/academic-research-agents/issues',
        'About': "# Academic Research Assistant v1.0\nPowered by Multi-Agent AI System"
    }
)

# Các nút bị khóa trong lúc pipeline chạy, vì bấm vào là Streamlit hủy lượt đang chạy
running = st.session_state.pop("start_pipeline", False)
if "messages" not in st.session_state:
    st.session_state.messages = []
if "rag_messages" not in st.session_state:
    st.session_state.rag_messages = []

# ============================================================================
# SIDEBAR
# ============================================================================
with st.sidebar:
    st.markdown("**Academic Research Assistant**")

    mode = st.radio(
        "Chức năng",
        ["Nghiên cứu", "Hỏi đáp", "Kho paper"],
        captions=["Tìm paper và viết Literature Review", "Đặt câu hỏi về các paper đã lưu", "Xem các paper đã lưu"],
        label_visibility="collapsed",
        disabled=running,
        key="page",
        bind="query-params",
    )

    if mode == "Hỏi đáp":
        top_k = st.slider("Số paper dùng để trả lời", 1, 10, 3)

    st.divider()
    total_docs = None  # không đọc được kho
    try:
        collection = get_chroma_collection()
        total_docs = collection.count()
        col_total, col_years = st.columns([2, 3])
        col_total.metric("Paper đã lưu", total_docs)

        if total_docs > 0:
            results = collection.get(include=["metadatas"])
            years = [m.get('year', 'Unknown') for m in results['metadatas']]
            col_years.metric("Năm", f"{min(years)} - {max(years)}" if years else "N/A")
    except Exception as e:
        st.error(f"Không đọc được kho paper: {str(e)[:50]}", icon=":material/error:")

    with st.expander("Công nghệ sử dụng"):
        st.markdown(f"""
- **LLM**: {OLLAMA_MODEL} (Ollama)
- **Orchestration**: LangGraph
- **Agents**: CrewAI
- **Vector DB**: ChromaDB
- **Embedding**: nomic-embed-text
""")

# ============================================================================
# TRANG 1: NGHIÊN CỨU
# ============================================================================
if mode == "Nghiên cứu":
    st.title("Nghiên cứu", anchor=False)

    intro = st.empty()  # chỗ cố định, để phần giới thiệu biến mất ngay khi bắt đầu chạy
    if not st.session_state.messages:
        intro.markdown(
            "Nhập một chủ đề ở ô bên dưới, ví dụ *retrieval-augmented generation*. Hệ thống sẽ lần lượt:\n\n"
            "1. Tìm các paper liên quan trên arXiv\n"
            "2. Tải và đọc PDF\n"
            "3. Phân tích từng paper: vấn đề, phương pháp, kết quả, hạn chế\n"
            "4. Viết Literature Review có trích dẫn\n"
            "5. Phản biện bài viết và sửa lại nếu cần\n\n"
            "Paper đã phân tích được lưu vào kho để hỏi đáp về sau."
        )

    for idx, message in enumerate(st.session_state.messages):
        with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
            show_message(message, idx, latest=message is st.session_state.messages[-1])

    if prompt := st.chat_input("Nhập chủ đề nghiên cứu…", disabled=running):
        st.session_state.messages.append({"role": "user", "content": prompt})
        st.session_state.start_pipeline = True
        st.rerun()  # vẽ lại trang với các nút đã khóa rồi mới chạy pipeline

    if running:
        prompt = st.session_state.messages[-1]["content"]
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            status = st.status(STEPS["search"][1], expanded=True)
            steps_box = status.empty()
            st.caption("Đừng tải lại hoặc đóng trang khi đang chạy, kết quả sẽ không hiện ra.")

            try:
                # Initialize state
                initial_state = {
                    "topic": prompt,
                    "search_results": [],
                    "markdown_paths": [],
                    "analyses": [],
                    "literature_review": "",
                    "critique_result": None,
                    "retry_count": 0,
                    "status": "",
                    "error_message": ""
                }
                failure_statuses = {
                    "search_failed",
                    "parse_failed",
                    "analyze_failed",
                    "revision_failed",
                }
                done = []

                def show_running(node):
                    status.update(label=STEPS[node][1], expanded=True)
                    steps_box.markdown(checklist(done, node))

                show_running("search")
                for chunk in research_graph.stream(initial_state, stream_mode="updates"):
                    node_name = list(chunk.keys())[0]
                    node_data = chunk[node_name]
                    initial_state.update(node_data)

                    if initial_state.get("status") in failure_statuses:
                        break
                    done.append(step_result(node_name, node_data))

                    # stream chỉ báo khi một node đã xong, nên hiện bước kế tiếp
                    next_node = "revise" if initial_state.get("status") == "needs_revision" else NEXT_NODE.get(node_name)
                    if next_node:
                        show_running(next_node)

                if initial_state["literature_review"]:
                    message = {
                        "content": f"Kết quả cho chủ đề **{prompt}**",
                        "literature_review": initial_state["literature_review"],
                        "warning": review_warning(initial_state),
                        "papers": [
                            {
                                "Paper": f"[{i}] {a['metadata']['title']}",
                                "Liên quan": score(a.get("relevance_score")),
                                "Độ mới": score(a.get("novelty_score")),
                            }
                            for i, a in enumerate(initial_state["analyses"], 1)
                        ],
                        "files": initial_state["markdown_paths"],
                    }
                else:
                    message = {"error": f"Dừng ở bước “{STEPS[node_name][0]}”: {initial_state['error_message']}\n\n"
                                        "Hãy thử lại hoặc diễn đạt chủ đề theo cách khác."}
            except Exception as e:
                message = {"error": f"Lỗi hệ thống: {e}", "details": traceback.format_exc()}

        # Kết quả nằm trong lịch sử chat nên không mất khi bấm nút khác
        st.session_state.messages.append({"role": "assistant", **message})
        st.rerun()  # mở khóa các nút

# ============================================================================
# TRANG 2: HỎI ĐÁP (RAG)
# ============================================================================
elif mode == "Hỏi đáp":
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.title("Hỏi đáp", anchor=False, width="content")
        if st.session_state.rag_messages and st.button("Xóa lịch sử chat", icon=":material/delete_sweep:"):
            st.session_state.rag_messages = []
            st.rerun()

    intro = st.empty()
    if not st.session_state.rag_messages:
        intro.markdown("Hỏi về các paper đã lưu trong kho. Câu trả lời được tổng hợp từ những paper gần với câu hỏi nhất và có ghi nguồn.")

    for message in st.session_state.rag_messages:
        with st.chat_message(message["role"], avatar=AVATARS[message["role"]]):
            st.markdown(message["content"])
            if message.get("sources"):
                with st.expander(f"Nguồn tham khảo ({len(message['sources'])} paper)", icon=":material/library_books:"):
                    st.caption(f"Độ tương đồng trung bình với câu hỏi: {message['confidence']}/10")
                    for src in message["sources"]:
                        st.markdown(
                            f"**[{src['number']}] {src['title']}** ({src['year']})  \n"
                            f"{src['authors']}  \nTương đồng: {src['similarity']}/10"
                        )

    if query := st.chat_input("Đặt câu hỏi, ví dụ: What are the limitations of RAG?"):
        with st.chat_message("user", avatar=AVATARS["user"]):
            st.markdown(query)
        with st.chat_message("assistant", avatar=AVATARS["assistant"]):
            answer_box = st.empty()
            with st.spinner("Đang tìm và tổng hợp câu trả lời…"):
                result = rag_query(query, top_k=top_k, on_text=answer_box.markdown)
            answer_box.markdown(result["answer"])
        st.session_state.rag_messages += [
            {"role": "user", "content": query},
            {"role": "assistant", "content": result["answer"], "sources": result["sources"], "confidence": result["confidence"]},
        ]
        st.rerun()  # vẽ lại từ lịch sử, kèm nguồn tham khảo

# ============================================================================
# TRANG 3: KHO PAPER
# ============================================================================
else:
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.title("Kho paper", anchor=False, width="content")
        delete_confirmed = False
        if total_docs != 0:  # kho lỗi vẫn xóa được để tạo lại
            with st.popover("Xóa kho paper", icon=":material/delete:"):
                st.warning("Toàn bộ paper đã lưu sẽ bị xóa vĩnh viễn. Không khôi phục được.")
                delete_confirmed = st.button("Xóa vĩnh viễn", type="primary", width="stretch")
    if delete_confirmed:
        from src.utils.knowledge_base import reset_knowledge_base

        with st.spinner("Đang xóa kho paper…"):
            success, message = reset_knowledge_base()
        if success:
            # Tạo lại thư mục trống để ChromaDB không báo lỗi
            Path("data/chroma_db").mkdir(parents=True, exist_ok=True)
            st.rerun()
        else:
            st.error(message, icon=":material/error:")

    try:
        results = get_chroma_collection().get(include=["metadatas", "documents"])
        papers = list(zip(results['metadatas'], results['documents']))

        if not papers:
            st.info("Kho đang trống. Chạy một lượt ở trang Nghiên cứu để thêm paper.", icon=":material/inbox:")
        else:
            keyword = st.text_input("Lọc theo tên paper, tác giả hoặc năm", icon=":material/search:").strip().lower()
            shown = [
                (m, doc) for m, doc in papers
                if keyword in f"{m.get('title')} {m.get('authors')} {m.get('year')}".lower()
            ]
            st.caption(f"{len(shown)}/{len(papers)} paper")
            if not shown:
                st.info("Không có paper nào khớp. Thử từ khóa khác.", icon=":material/search_off:")

            for metadata, doc in shown:
                with st.expander(f"{metadata.get('title', 'Unknown')} :gray[({metadata.get('year', 'N/A')})]"):
                    facts = [metadata.get('authors', 'N/A'), metadata.get('venue', 'N/A')]
                    if metadata.get('novelty_score'):
                        facts.append(f"Độ mới {score(metadata['novelty_score'])}")
                    st.caption(" · ".join(facts))
                    # Phần đầu của doc lặp lại tên, tác giả, năm đã hiện ở trên
                    content = doc.split("One Sentence Summary:\n", 1)[-1]
                    st.markdown(re.sub(r"(?m)^([A-Z][A-Za-z ]+):$", r"**\1**  ", content))

    except Exception as e:
        st.error(f"Không đọc được kho paper: {str(e)}", icon=":material/error:")
