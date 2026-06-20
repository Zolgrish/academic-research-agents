# poc/test_full_pipeline.py
import sys
import json
from pathlib import Path
from rich import print
from rich.panel import Panel

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.graph.workflow import research_graph

def main():
    print(Panel.fit("[bold cyan]🚀 Chạy LangGraph Pipeline (Optimized)[/]", border_style="cyan"))
    
    initial_state = {
        "topic": "Retrieval-Augmented Generation RAG",
        "search_results": [],
        "markdown_paths": [],
        "analyses": [],
        "status": "started",
        "error_message": ""
    }
    
    print("\n[bold yellow]⏳ Đang thực thi Graph... (Có thể mất 3-5 phút)[/]\n")
    final_state = research_graph.invoke(initial_state)
    
    # === BÁO CÁO KẾT QUẢ ===
    print("\n" + "="*60)
    status = final_state.get('status', 'unknown')
    if status == "completed":
        print("[bold green]✅ PIPELINE HOÀN TẤT![/]")
    else:
        print(f"[bold red]❌ PIPELINE DỪNG SỚM Ở TRẠNG THÁI: {status.upper()}[/]")
        if final_state.get('error_message'):
            print(f"[yellow]📝 Lý do: {final_state['error_message']}[/]")
    print("="*60)
    
    print(f"\n📊 Thống kê:")
    print(f"   📄 Papers tìm thấy: {len(final_state['search_results'])}")
    print(f"   📂 Files Markdown: {len(final_state['markdown_paths'])}")
    print(f"   🧠 JSON analyses: {len(final_state['analyses'])}")
    
    if final_state['analyses']:
        output_path = Path("data/chunks/pipeline_result.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(final_state['analyses'], indent=2, ensure_ascii=False), 
            encoding='utf-8'
        )
        print(f"\n[green]💾 Đã lưu kết quả vào: {output_path}[/]")
        
        print("\n🏆 Danh sách papers đã phân tích:")
        for i, analysis in enumerate(final_state['analyses'], 1):
            title = analysis.get('metadata', {}).get('title', 'Unknown').replace('**', '') # <-- Thêm .replace('**', '')
            year = analysis.get('metadata', {}).get('year', 'N/A')
            score = analysis.get('relevance_score', 'N/A')
            print(f"  {i}. [{year}] {title} (Relevance: {score}/10)")

if __name__ == "__main__":
    main()