import streamlit as st
import sys
import os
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
        reason = f"Không sửa được bài theo góp ý của Critic ({state.get('error_message')}). Đây là bản trước khi sửa."
    elif critique.get("is_valid") is None:
        reason = "Bài viết chưa được kiểm chứng."
    elif not critique["is_valid"]:
        reason = f"Critic vẫn chưa duyệt bài sau {MAX_REVISIONS} lần sửa (điểm {critique.get('score') or 'N/A'}/10)."
    else:
        return ""
    return f"⚠️ {reason}\n\n**Góp ý của Critic:** {critique.get('feedback') or 'Không có'}"


RUNNING = {
    "search": "🔍 Đang tìm kiếm papers...",
    "parse": "📥 Đang tải và parse PDFs...",
    "analyze": "🧠 Đang phân tích nội dung (bước lâu nhất)...",
    "synthesize": "📝 Đang viết Literature Review...",
    "critique": "🔍 Đang phản biện...",
    "revise": "✏️ Đang sửa Literature Review theo phản biện...",
}
NEXT_NODE = {"search": "parse", "parse": "analyze", "analyze": "synthesize", "synthesize": "critique", "revise": "critique"}

# ============================================================================
# CẤU HÌNH TRANG
# ============================================================================
st.set_page_config(
    page_title="🎓 Academic Research Assistant",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        'Get Help': 'https://github.com/Zolgrish/academic-research-agents',
        'Report a bug': 'https://github.com/Zolgrish/academic-research-agents/issues',
        'About': "# Academic Research Assistant v1.0\nPowered by Multi-Agent AI System"
    }
)

# ============================================================================
# CUSTOM CSS - CHATBOT STYLE
# ============================================================================
st.markdown("""
    <style>
    /* Main container */
    .main > div {padding-top: 2rem;}
    
    /* Chat message styling */
    .stChatMessage {
        border-radius: 15px;
        padding: 1rem;
        margin-bottom: 1rem;
        animation: fadeIn 0.3s ease-in;
    }
    
    @keyframes fadeIn {
        from {opacity: 0; transform: translateY(10px);}
        to {opacity: 1; transform: translateY(0);}
    }
    
    /* User message */
    .stChatMessage[data-testid="stChatMessage"]:nth-child(odd) {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
    }
    
    /* Assistant message */
    .stChatMessage[data-testid="stChatMessage"]:nth-child(even) {
        background: #f0f2f6;
        border-left: 4px solid #667eea;
    }
    
    /* Sidebar styling */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1e293b 0%, #0f172a 100%);
        color: white;
    }
    
    /* Buttons */
    .stButton>button {
        border-radius: 10px;
        font-weight: 600;
        transition: all 0.3s ease;
    }
    
    .stButton>button:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.4);
    }
    
    /* Progress bar */
    .stProgress > div > div > div > div {
        background: linear-gradient(90deg, #667eea 0%, #764ba2 100%);
    }
    
    /* Code blocks */
    pre {
        border-radius: 8px;
        background: #1e293b;
    }
    
    /* Headers */
    h1, h2, h3 {
        color: #1e293b;
    }
    
    /* Status indicators */
    .status-running {color: #f59e0b; font-weight: bold;}
    .status-success {color: #10b981; font-weight: bold;}
    .status-error {color: #ef4444; font-weight: bold;}
    </style>
""", unsafe_allow_html=True)

# ============================================================================
# SIDEBAR - CONFIGURATION
# ============================================================================
with st.sidebar:
    st.title("🎛️ Control Panel")
    st.markdown("---")
    
    # App mode selection
    mode = st.radio(
        "📌 Mode",
        ["💬 Chat với Research Assistant", "🔍 Semantic Search (RAG)", "📊 View Knowledge Base"],
        label_visibility="collapsed"
    )
        
    # RAG settings
    if "🔍 Semantic Search" in mode:
        top_k = st.slider("Số lượng paper hiển thị", 1, 10, 3)
    
    st.markdown("---")
    
    # Tech stack info
    st.subheader("🛠️ Tech Stack")
    st.info(f"""
    - **LLM**: {OLLAMA_MODEL} (Ollama)
    - **Orchestration**: LangGraph
    - **Agents**: CrewAI
    - **Vector DB**: ChromaDB
    - **Embedding**: nomic-embed-text
    """)
    
    # Knowledge Base stats
    st.markdown("---")
    st.subheader("📊 Database Stats")
    db_stats = st.empty()

    def show_db_stats():
        with db_stats.container():
            try:
                collection = get_chroma_collection()
                total_docs = collection.count()
                st.metric("Total Papers", total_docs)

                if total_docs > 0:
                    results = collection.get(include=["metadatas"])
                    years = [m.get('year', 'Unknown') for m in results['metadatas']]
                    st.metric("Year Range", f"{min(years)} - {max(years)}" if years else "N/A")
            except Exception as e:
                st.error(f"DB Error: {str(e)[:50]}")

    show_db_stats()
    
    # Clear database button
    st.markdown("---")
    with st.popover("🗑️ Xóa Knowledge Base", use_container_width=True):
        st.warning("Toàn bộ paper đã lưu sẽ bị xóa vĩnh viễn. Không khôi phục được.")
        delete_confirmed = st.button("Xóa vĩnh viễn", type="primary", use_container_width=True)
    if delete_confirmed:
        from src.utils.knowledge_base import reset_knowledge_base
        
        with st.spinner("Đang dọn dẹp database..."):
            success, message = reset_knowledge_base()
            if success:
                st.success(f"✅ {message}")
                # Tạo lại thư mục trống để ChromaDB không báo lỗi
                CHROMA_PERSIST_DIR = Path("data/chroma_db")
                CHROMA_PERSIST_DIR.mkdir(parents=True, exist_ok=True)
                st.rerun()
            else:
                st.error(f"❌ {message}")

# ============================================================================
# MAIN CONTENT
# ============================================================================

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pipeline_running" not in st.session_state:
    st.session_state.pipeline_running = False
if "last_results" not in st.session_state:
    st.session_state.last_results = None

# Header
st.title("🎓 Academic Research Assistant")
st.markdown("""
<div style='background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
            padding: 1.5rem; border-radius: 15px; color: white; margin-bottom: 2rem;'>
    <h3 style='margin: 0; color: white;'>📚 Multi-Agent AI Research System</h3>
    <p style='margin: 0.5rem 0 0 0; opacity: 0.9;'>
        Tự động nghiên cứu, phân tích và tổng hợp tài liệu học thuật với AI Agents
    </p>
</div>
""", unsafe_allow_html=True)

# ============================================================================
# MODE 1: CHAT WITH RESEARCH ASSISTANT
# ============================================================================
if "💬 Chat với Research Assistant" in mode:
    st.subheader("💬 Trò chuyện với Research Assistant")
    
    # Display chat messages
    for idx, message in enumerate(st.session_state.messages):
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("warning"):
                st.warning(message["warning"])
            if "files" in message:
                for file_path in message["files"]:
                    st.markdown(f"📄 `{file_path}`")
            if "literature_review" in message:
                with st.expander("📄 Xem Literature Review đầy đủ"):
                    st.markdown(message["literature_review"])
                    st.download_button(
                        label="📥 Tải xuống Markdown",
                        data=message["literature_review"],
                        file_name=f"literature_review_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
                        mime="text/markdown",
                        key=f"download_review_{idx}" # <-- Thêm dòng này
                    )
    
    # Chat input
    if prompt := st.chat_input("Nhập chủ đề nghiên cứu hoặc câu hỏi..."):
        # Add user message
        st.session_state.messages.append({"role": "user", "content": prompt})
        
        with st.chat_message("user"):
            st.markdown(prompt)
        
        # Process with assistant
        with st.chat_message("assistant"):
            if st.session_state.pipeline_running:
                st.warning(" Pipeline đang chạy, vui lòng đợi...")
            else:
                st.session_state.pipeline_running = True
                
                # Show progress
                progress_bar = st.progress(0)
                status_text = st.empty()
                log_container = st.expander("📋 Chi tiết tiến trình", expanded=True)
                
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
                    
                    # Stream pipeline execution
                    with log_container:
                        step = 0
                        # Base pipeline có 5 node. Mỗi revision thêm 1 revise + 1 critique.
                        total_steps = 5 + (MAX_REVISIONS * 2)
                        failure_statuses = {
                            "search_failed",
                            "parse_failed",
                            "analyze_failed",
                            "revision_failed",
                        }
                        
                        def show_running(node):
                            status_text.markdown(f"<span class='status-running'>{RUNNING[node]}</span>", unsafe_allow_html=True)

                        show_running("search")
                        for chunk in research_graph.stream(initial_state, stream_mode="updates"):
                            node_name = list(chunk.keys())[0]
                            node_data = chunk[node_name]
                            
                            # Update state
                            initial_state.update(node_data)
                            
                            # Update progress
                            step += 1
                            progress = min(step / total_steps, 1.0)
                            progress_bar.progress(progress)
                            
                            # Log messages
                            if node_name == "search":
                                count = len(node_data.get('search_results', []))
                                st.success(f"✅ **Search Agent**: Tìm thấy {count} papers")
                            
                            elif node_name == "parse":
                                count = len(node_data.get('markdown_paths', []))
                                st.success(f"✅ **Parser Agent**: Đã parse {count} files")
                            
                            elif node_name == "analyze":
                                count = len(node_data.get('analyses', []))
                                st.success(f"✅ **Analyzer Agent**: Đã trích xuất {count} analyses")
                            
                            elif node_name == "synthesize":
                                st.success(f"✅ **Synthesizer Agent**: Đã hoàn thành bản nháp")

                            elif node_name == "revise":
                                revision_no = initial_state.get("retry_count", 0)
                                if node_data.get("status") != "revision_failed":
                                    st.success(f"✅ **Revision Node**: Đã hoàn thành revision #{revision_no}")
                            
                            elif node_name == "critique":
                                critique = node_data.get('critique_result') or {}
                                if critique.get("is_valid"):
                                    st.success(f"✅ **Critic Agent**: Duyệt, chấm {critique.get('score') or 'N/A'}/10")
                                else:
                                    st.info(f"🧐 **Critic Agent**: Chưa duyệt, chấm {critique.get('score') or 'N/A'}/10")
                            
                            # Check for errors
                            if initial_state.get("status") in failure_statuses:
                                status_text.markdown(f"<span class='status-error'>❌ Lỗi tại {node_name}</span>", unsafe_allow_html=True)
                                st.error(f"❌ Lỗi: {initial_state.get('error_message', 'Unknown error')}")
                                progress_bar.empty()
                                status_text.empty()
                                break

                            # stream chỉ báo khi một node đã xong, nên hiện bước kế tiếp
                            next_node = "revise" if initial_state.get("status") == "needs_revision" else NEXT_NODE.get(node_name)
                            if next_node:
                                show_running(next_node)
                    
                    # Final result
                    if initial_state.get("literature_review"):
                        warning = review_warning(initial_state)
                        status_text.markdown(f"<span class='status-success'>✅ Hoàn thành!</span>", unsafe_allow_html=True)
                        progress_bar.progress(1.0)
                        
                        # Display summary
                        st.markdown("### 🎉 Kết quả nghiên cứu")
                        if warning:
                            st.warning(warning)
                        st.markdown(f"**Chủ đề:** {prompt}")
                        st.markdown(f"**Số papers phân tích:** {len(initial_state.get('analyses', []))}")
                        
                        # === HIỂN THỊ ĐIỂM RELEVANCE & NOVELTY CỦA TỪNG PAPER ===
                        st.markdown("#### 📊 Bảng đánh giá các Papers:")
                        for i, analysis in enumerate(initial_state.get('analyses', []), 1):
                            meta = analysis.get('metadata', {})
                            title = meta.get('title', 'Unknown')
                            rel_score = analysis.get('relevance_score') or 'N/A'
                            nov_score = analysis.get('novelty_score') or 'N/A'
                            st.markdown(f"- **[{i}] {title}**\n  - 🎯 Relevance: **{rel_score}/10** | 💡 Novelty: **{nov_score}/10**")
                        st.markdown("---")
                        
                        # Save to session
                        st.session_state.last_results = initial_state
                        
                        # Add to chat history
                        assistant_message = {
                            "role": "assistant",
                            "content": f"✅ Đã hoàn thành nghiên cứu về **'{prompt}'**",
                            "literature_review": initial_state["literature_review"],
                            "warning": warning,
                            "files": initial_state.get('markdown_paths', [])
                        }
                        st.session_state.messages.append(assistant_message)
                        
                        # Show literature review
                        with st.expander("📄 Xem Literature Review", expanded=True):
                            st.markdown(initial_state["literature_review"])
                        
                        # Download button
                        st.download_button(
                            label="📥 Tải xuống Literature Review",
                            data=initial_state["literature_review"],
                            file_name=f"literature_review_{prompt.replace(' ', '_')[:30]}.md",
                            mime="text/markdown",
                            use_container_width=True
                        )
                    
                except Exception as e:
                    status_text.markdown(f"<span class='status-error'>💥 Lỗi hệ thống</span>", unsafe_allow_html=True)
                    st.error(f"❌ Lỗi: {str(e)}")
                    import traceback
                    st.code(traceback.format_exc())
                
                finally:
                    st.session_state.pipeline_running = False
                    progress_bar.empty()
                    status_text.empty()
                    show_db_stats()  # sidebar được vẽ trước khi pipeline lưu paper

# ============================================================================
# MODE 2: SEMANTIC SEARCH (RAG)
# ============================================================================
elif "🔍 Semantic Search (RAG)" in mode:
    st.subheader("🤖 RAG Chatbot - Hỏi đáp với Kho Tri thức")
    st.info("💡 Hỏi bất kỳ điều gì về các paper đã được thu thập. Hệ thống sẽ tìm kiếm ngữ nghĩa và **tổng hợp câu trả lời** từ nhiều papers.")
    
    # Khởi tạo chat history cho RAG
    if "rag_messages" not in st.session_state:
        st.session_state.rag_messages = []
    
    # Hiển thị chat history
    for idx, message in enumerate(st.session_state.rag_messages):
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            
            # Hiển thị sources nếu có
            if "sources" in message and message["sources"]:
                with st.expander(f"📚 Nguồn tham khảo ({len(message['sources'])} papers)"):
                    for src in message["sources"]:
                        st.markdown(f"**[{src['number']}] {src['title']}** ({src['year']})")
                        st.caption(f"Authors: {src['authors']}")
                        st.caption(f"Similarity: {src['similarity']}/10")
                        st.markdown("---")
    
    # Chat input
    if query := st.chat_input("Đặt câu hỏi về các papers... (ví dụ: What are the limitations of RAG?)"):
        # Add user message
        st.session_state.rag_messages.append({"role": "user", "content": query})
        with st.chat_message("user"):
            st.markdown(query)
        
        # Generate response với RAG
        with st.chat_message("assistant"):
            answer_box = st.empty()
            with st.spinner("🔄 Đang tìm kiếm và tổng hợp câu trả lời..."):
                # Gọi RAG query (truyền biến top_k từ sidebar vào)
                result = rag_query(query, top_k=top_k, on_text=answer_box.markdown)

            answer = result["answer"]
            sources = result["sources"]
            confidence = result["confidence"]

            answer_box.markdown(answer)

            # Hiển thị confidence score
            if confidence > 0:
                st.metric("Độ tin cậy (Average Similarity)", f"{confidence}/10")

            # Hiển thị sources
            if sources:
                with st.expander(f"📚 Nguồn tham khảo ({len(sources)} papers)"):
                    for src in sources:
                        st.markdown(f"**[{src['number']}] {src['title']}** ({src['year']})")
                        st.caption(f"Authors: {src['authors']}")
                        st.caption(f"Similarity: {src['similarity']}/10")
                        st.markdown("---")

            # Save to history
            st.session_state.rag_messages.append({
                "role": "assistant",
                "content": answer,
                "sources": sources
            })
    
    # Clear chat button
    if st.button("🗑️ Xóa lịch sử chat", use_container_width=True):
        st.session_state.rag_messages = []
        st.rerun()

# ============================================================================
# MODE 3: VIEW KNOWLEDGE BASE
# ============================================================================
elif "📊 View Knowledge Base" in mode:
    st.subheader("📊 Danh sách Papers trong Knowledge Base")
    
    try:
        collection = get_chroma_collection()
        total = collection.count()
        
        if total == 0:
            st.warning("📭 Knowledge Base đang trống. Hãy chạy pipeline để nạp dữ liệu.")
        else:
            st.metric("Total Papers", total)
            
            # Get all data
            results = collection.get(include=["metadatas", "documents"])
            
            # Display as table
            for i, (id_, metadata, doc) in enumerate(zip(results['ids'], results['metadatas'], results['documents']), 1):
                # Bỏ đoạn [:100]...
                title = metadata.get('title', 'Unknown')
                with st.expander(f"📄 [{i}] {title}"):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        st.markdown(f"**Year:** {metadata.get('year', 'N/A')}")
                    with col2:
                        st.markdown(f"**Venue:** {metadata.get('venue', 'N/A')}")
                    with col3:
                        # Sửa key lấy score
                        st.markdown(f"**Relevance:** {metadata.get('relevance_score') or 'N/A'}/10")
                    
                    st.markdown(f"**Authors:** {metadata.get('authors', 'N/A')}")
                    st.markdown("---")
                    st.markdown("**Full Extracted Content:**")
                    # Hiển thị toàn bộ nội dung (bao gồm Research Problem, Methodology, v.v.)
                    st.markdown(doc)
    
    except Exception as e:
        st.error(f"❌ Lỗi truy xuất database: {str(e)}")
