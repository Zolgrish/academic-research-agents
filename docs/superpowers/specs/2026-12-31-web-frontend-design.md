# Thiết kế: giao diện web riêng thay cho Streamlit

Ngày 2026-12-31. Trạng thái: **chờ duyệt**, chưa có code.
Hình mẫu: [2026-12-31-web-frontend-mockup.html](2026-12-31-web-frontend-mockup.html), nút A.

Dấu (★) là quyết định tôi tự chọn, bạn chưa nói tới. Hãy xem kỹ các chỗ này.

## Mục đích

Dùng project làm portfolio. Người xem mở một đường link là hiểu trong vài giây: nhiều agent tìm và đọc paper, viết bài tổng quan có trích dẫn, và một Critic bắt sửa trước khi duyệt.

**Hai nhóm người dùng**
- Người xem portfolio: không có GPU, không cài gì, xem bản demo tĩnh.
- Bạn: chạy thật trên máy mình.

**Xong khi**
1. Bản chạy thật làm được mọi việc app Streamlit đang làm.
2. Tải lại trang giữa lúc chạy không mất lượt chạy.
3. Bấm số trích dẫn thì thấy paper đó ngay cạnh bài viết.
4. Bản demo tĩnh chạy được mà không cần server hay API key.

**Không làm trong lần này:** đăng nhập, nhiều người dùng, sửa bài trên web, ghi chú của Critic cạnh từng câu, đổi prompt hay cách chấm điểm, chế độ tối (★ app hiện tại có, bản đầu chỉ làm nền sáng).

**Coi là hỏng nếu:** demo làm người xem tưởng đang chạy thật; bài chưa được duyệt trông giống bài đã duyệt; bản đồ hiện tiến độ mà pipeline chưa làm.

## Các cách đã cân nhắc

| Cách | Được | Mất |
|---|---|---|
| Làm đậm Streamlit | Ít công nhất | Không có demo tĩnh, không xem nguồn cạnh bài, tải lại trang là mất lượt chạy |
| **React + Vite + FastAPI (chọn)** | Một bản build dùng cho cả chạy thật lẫn demo tĩnh | Thêm một lớp API và một ngôn ngữ để bảo trì |
| Next.js + FastAPI (gpt-researcher, deer-flow dùng Next.js) | Hệ sinh thái lớn | App này không cần render phía server, thêm một server Node |

Về hình thức, bạn đã chọn **A. Bản đồ tuyến** thay vì B (bản thảo phản biện) và C (kệ sách).

## Kiến trúc

```text
Trình duyệt ── JSON + SSE ──> FastAPI (src/api) ──> research_graph, rag_query, ChromaDB
                                  │
                                  └── data/runs/<id>.jsonl   (nhật ký sự kiện của từng lượt)

Bản demo:  Trình duyệt ──> file .jsonl có sẵn trong bản build
```

**Ý chính:** mỗi lượt chạy là một danh sách sự kiện. FE có đúng một hàm biến danh sách sự kiện thành màn hình. Chạy thật, tải lại trang, xem lượt cũ và demo đều đi qua hàm đó, nên không phải viết bốn lần.

### Sự kiện

Mỗi dòng trong file `.jsonl` là một sự kiện `{id, at, type, data}`. `id` tăng dần từ 1.

| `type` | `data` | Khi nào |
|---|---|---|
| `run_started` | `topic` | Bắt đầu |
| `step_started` | `step` | Trước mỗi bước: `search`, `parse`, `analyze`, `synthesize`, `critique`, `revise` |
| `papers_found` | danh sách `arxiv_id`, `title`, `authors`, `year` | `search` xong |
| `paper_done` | `step`, `arxiv_id`, `ok` | Từng paper xong trong `parse` hoặc `analyze` |
| `analyses` | các bản phân tích, theo đúng thứ tự trích dẫn, không kèm `result_tables` | `analyze` xong |
| `draft` | `markdown`, `fallback` | `synthesize` hoặc `revise` xong |
| `critique` | `is_valid`, `score`, `feedback` | Mỗi lần Critic chấm |
| `run_finished` | `outcome`, `step` | Kết thúc |

`outcome` có các giá trị sau, và FE viết câu chữ cho từng giá trị:

| `outcome` | Nghĩa | Có bài viết |
|---|---|---|
| `approved` | Critic duyệt | Có |
| `not_approved` | Hết lượt sửa mà chưa duyệt | Có, kèm cảnh báo |
| `unverified` | Critic không chấm được | Có, kèm cảnh báo |
| `revision_failed` | Sửa hỏng, giữ bản trước khi sửa | Có, kèm cảnh báo |
| `failed` | Dừng ở `step` | Không |
| `stopped` | Người dùng dừng | Có nếu đã qua `synthesize` |
| `interrupted` | Server tắt giữa chừng | Có nếu đã qua `synthesize` |

**Bảng số chép từ paper** (`result_tables`) không vào nhật ký và không ra API: FE không cần, và nhiều paper không phải CC BY.

`fallback` là `true` khi mọi LLM đều hỏng và bài chỉ là danh sách phân tích; FE ghi rõ điều này trên bài.

`data/runs/` thêm vào `.gitignore`. Báo cáo cũ trong `data/reports/` không có nhật ký nên không hiện trong danh sách lượt cũ.

**Số trích dẫn** `[n]` là vị trí trong `analyses`, không phải trong `papers_found`, vì paper có thể rớt ở `parse` hoặc `analyze`. Màu tuyến gắn với `arxiv_id`, nên màu không đổi khi số thay đổi.

### API

| Đường dẫn | Việc |
|---|---|
| `POST /api/runs` `{topic}` | Bắt đầu; trả `409` nếu đang có lượt chạy |
| `GET /api/runs` | Danh sách lượt cũ, mới nhất trước |
| `GET /api/runs/{id}/events` | SSE: phát lại từ `Last-Event-ID` rồi theo dõi tiếp; FE tự đóng khi gặp `run_finished` |
| `POST /api/runs/{id}/stop` | Xin dừng |
| `POST /api/ask` `{question, top_k}` | SSE: câu trả lời lớn dần, rồi nguồn |
| `GET /api/papers` | Kho paper |
| `DELETE /api/papers` | Xóa toàn bộ kho |
| `GET /api/status` | Tên model và lượt đang chạy |

- **Một lượt một lúc**, chạy trong một thread nền, vì chỉ có một GPU. Khi đang chạy, `ask` và `DELETE /api/papers` cũng trả `409`: Ollama và Marker tranh VRAM, còn pipeline đang ghi vào kho.
- **Dừng** có tác dụng ở sự kiện kế tiếp, tức là sau khi xong paper hoặc bước hiện tại. Nút ghi "Stop after this step", không hứa dừng ngay.
- **Server khởi động lại:** lượt chưa có `run_finished` được ghi thêm `interrupted`. Không chạy tiếp từ giữa.
- **Lỗi:** API không trả thông báo lỗi thô, vì lỗi của Groq có mã tổ chức. Chi tiết in ra terminal như hiện nay, FE hiện câu theo `outcome` và `step`.
- **An toàn:** chỉ nghe ở `127.0.0.1`, kiểm tra header `Host`, không bật CORS, và mọi lệnh thay đổi dữ liệu phải có `Content-Type: application/json`. Nhờ vậy trang web khác không gọi lén được vào app trên máy.

### Thay đổi trong `src/`

Pipeline giữ nguyên, trừ ba chỗ nhỏ:

1. (★) `parse_node` và `analyze_node` báo sau mỗi paper bằng `get_stream_writer()` của LangGraph. Không có bước này thì ba tuyến luôn đi cùng lúc, và người xem không thấy gì trong bước lâu nhất. Đã thử trên LangGraph 1.0.1: chạy được trong graph, nhưng **báo lỗi khi gọi node trực tiếp như test đang làm**, nên cần một hàm bọc bỏ qua khi ở ngoài graph.
2. Các câu tiếng Việt mà node đưa vào kết quả (`critique_node`, bài dự phòng của `synthesize_node`, `rag_query`) đổi sang tiếng Anh, sửa test tương ứng.
3. `rag_query` đang trả lỗi LLM thô như một câu trả lời. Thêm cờ `error` để API và FE phân biệt được, còn chi tiết chỉ in ra terminal.

### FastAPI

Dùng `fastapi==0.141.1`, đã có SSE. Bản mới nhất (0.170.9) kéo `opentelemetry-api` lên 1.46, trong khi `opentelemetry-sdk` 1.34.1 mà CrewAI kéo theo đòi đúng 1.34.1. Mới thử bằng `uv --dry-run`, chưa cài thật.

## Giao diện

Ngôn ngữ (★): **tiếng Anh**, vì bài tổng quan bằng tiếng Anh. Chưa làm chuyển ngôn ngữ.

### Hệ hình ảnh

- **Font:** Overpass, họ chữ bắt nguồn từ biển báo giao thông, đủ dấu tiếng Việt. Đóng gói cùng app, không gọi Google Fonts.
- **Màu nền:** trắng cho nội dung, xám nhạt `#EEF0F2` cho vùng bản đồ, đen mực `#14181F` cho thanh trên và đoạn tuyến chung.
- **Màu tuyến:** xanh dương `#0B5FC0`, đỏ `#C4302B`, xanh lá `#0D7A4F`. Đủ ba màu vì pipeline lấy nhiều nhất ba paper. Màu tuyến **chỉ** dùng để chỉ paper, không dùng trang trí hay báo lỗi.
- **Không chỉ dựa vào màu:** đỏ và xanh lá khó phân biệt với người mù màu, nên tuyến và trích dẫn luôn kèm số hoặc tên.
- **Cảnh báo:** biểu tượng và chữ trên nền vàng nhạt, để không lẫn với tuyến đỏ.

### Trang Research

**Khi chưa có lượt nào:** ô nhập chủ đề lớn, vài chủ đề mẫu (bấm để điền vào ô, chưa chạy ngay), và danh sách lượt cũ.

**Một lượt chạy** có địa chỉ riêng `#/runs/<id>`, gồm bản đồ ở trên, bài viết bên trái, nguồn bên phải.

```text
Retrieval-augmented generation                          [Download .md]
3 papers, revised once, approved 9/10

  Find          Read          Analyze
① ●─────────────●─────────────●──╲      Write    Critique   Approved
② ●─────────────●─────────────●───═══════( )══════( )════════●
③ ●─────────────●─────────────●──╱        ╰┄ 5/10 ┄╯

Gains over earlier systems               ┌ Source 1, 2020 ──────────┐
RAG-Sequence reaches 44.5 on Natural     │ Retrieval-Augmented ...  │
Questions against 41.5 for DPR ①.        │ Method, results, limits  │
```

| Trạng thái | Bản đồ hiện gì |
|---|---|
| Đang tìm | Một tuyến xám, chưa biết có mấy paper |
| Đang chạy | Đoạn đã xong tô đậm, ga đang chạy nhấp nháy nhẹ, phần còn lại nét mờ |
| Paper bị rớt | Tuyến dừng ở ga đó bằng một vạch chặn, kèm chữ "Could not read" |
| Critic trả về | Vòng nét đứt từ Critique về Write, ghi điểm; tối đa hai vòng |
| Đã duyệt | Ga cuối đen đặc, chữ "Approved" |
| Chưa duyệt, chưa kiểm chứng, sửa hỏng | Ga cuối rỗng, tên ga nói rõ, và cảnh báo nằm **trên** bài viết kèm góp ý của Critic |
| Thất bại | Tuyến dừng tại bước lỗi, có nút chạy lại cùng chủ đề |

- **Trích dẫn:** `[1]` và `[1, 2]` trong bài thành nút tròn đúng màu tuyến. Bấm thì cột phải hiện paper đó: tóm tắt, phương pháp, kết quả, hạn chế, điểm, link arXiv. Số không khớp paper nào thì giữ nguyên chữ.
- **Cột nguồn** hiện **bản phân tích do AI trích**, không phải câu gốc trong paper, và phải ghi rõ như vậy.
- **Bài nháp:** hiện ngay khi `synthesize` xong, có nhãn "Draft, not checked yet", thay bằng bản sửa khi có.
- **Tải về:** file Markdown gốc như hiện nay.

### Trang Ask

Ô hỏi, câu trả lời hiện dần, nguồn bên phải như trang Research. Nút trích dẫn màu đen, vì ở đây có thể tới 10 nguồn. Chọn số paper dùng để trả lời (1 tới 10, mặc định 3). Lịch sử giữ trong tab, có nút xóa. Khi pipeline đang chạy thì khóa ô hỏi và nói lý do.

### Trang Library

Bảng paper: tên, tác giả, năm, loại (research hoặc survey), điểm mới. Lọc theo chữ và theo loại. Bấm một dòng để xem bản phân tích. Nút xóa kho mở hộp xác nhận ghi rõ số paper và "cannot be undone".

### Điện thoại và tiếp cận

- Dưới 900px: bản đồ xoay dọc, tuyến chạy từ trên xuống. Bấm trích dẫn thì nguồn trượt lên từ dưới, đóng bằng nút hoặc `Esc`.
- Bản đồ có một danh sách chữ tương đương cho trình đọc màn hình; mỗi lần đổi bước được đọc lên.
- Mọi nút dùng được bằng bàn phím, thấy rõ vị trí focus, chữ đạt tương phản 4.5:1.
- Tắt chuyển động khi máy đặt `prefers-reduced-motion`.

## Bản demo tĩnh

- Cùng code FE, build với cờ demo, đọc file `.jsonl` có sẵn thay cho API.
- **Nhãn cố định trên đầu trang:** "Recorded run. Playback is sped up." kèm link tới repo. Có nút "Skip to result".
- Phát lại trong khoảng 30 giây, giữ tỉ lệ thời gian giữa các bước; thời gian thật ghi cạnh bản đồ.
- Nội dung (★): 3 lượt nghiên cứu, 4 câu hỏi có sẵn ở trang Ask, và kho paper ở chế độ chỉ xem. Nên có một lượt bị Critic trả về và một lượt không được duyệt, để cho thấy bước kiểm chứng làm việc thật.
- **Lệnh xuất bản ghi** chép các lượt được chọn, chạy các câu hỏi mẫu một lần rồi lưu câu trả lời và nguồn, và lưu danh sách kho paper. Lệnh dừng lại nếu thấy `result_tables` hoặc đường dẫn trên máy trong kết quả. Bạn đọc lại bản ghi trước khi đưa lên mạng.
- Đưa lên GitHub Pages là bước riêng, **chỉ làm khi bạn đồng ý**.

## Tổ chức code

```text
src/api/
  main.py        # các đường dẫn API, phục vụ bản build của FE
  runs.py        # chạy pipeline ở nền, ghi và đọc nhật ký sự kiện
  export.py      # xuất bản ghi cho demo
web/
  src/run.ts         # kiểu dữ liệu và hàm biến sự kiện thành trạng thái màn hình
  src/api.ts         # gọi API, hoặc đọc bản ghi khi là demo
  src/RouteMap.tsx   # bản đồ tuyến
  src/Review.tsx     # bài viết và trích dẫn
  src/pages/         # Research, Ask, Library
```

- Thư viện FE: React, React Router, react-markdown (kèm remark-gfm cho bảng), Tailwind. Bản đồ là SVG tự vẽ, không cần thư viện biểu đồ. Không cần thư viện quản lý trạng thái.
- react-markdown không cho HTML thô chạy, vì bài viết do LLM tạo.
- Chạy thật: `npm run build` một lần, rồi `python -m src.api.main` phục vụ cả API và FE ở một địa chỉ.

## Kiểm tra

- **API** (`unittest`, graph giả như test hiện có): đủ thứ tự sự kiện cho từng `outcome`; nối lại từ `Last-Event-ID` không thiếu, không trùng; lượt thứ hai bị `409`; dừng; khởi động lại ghi `interrupted`; lỗi thô không lọt ra; sai `Host` bị từ chối; `result_tables` không có trong nhật ký, API và bản xuất.
- **Pipeline:** 96 test hiện có vẫn pass; thêm test cho báo tiến độ từng paper, kể cả paper bị rớt.
- **FE** (Vitest): hàm biến sự kiện thành trạng thái, chạy trên bản ghi mẫu cho từng `outcome`; tách trích dẫn.
- **Trên trình duyệt:** từng trạng thái ở bảng trên, 1280px và 375px, bàn phím, tải lại giữa chừng.
- **Chạy thật một lượt** với Ollama, Groq và GPU trước khi gỡ Streamlit.

## Thứ tự làm

| Bước | Kết quả dùng được |
|---|---|
| 1. API và nhật ký sự kiện | Chạy pipeline qua API, có test. Streamlit vẫn chạy như cũ, nhưng đừng chạy pipeline ở cả hai nơi cùng lúc |
| 2. Trang Research | Chạy thật trên giao diện mới |
| 3. Ask và Library | Đủ chức năng như Streamlit |
| 4. Demo tĩnh | Bản build mở được không cần server |
| 5. Gỡ Streamlit | Xóa `app.py`, `.streamlit/`, test giao diện cũ; cập nhật README và `docs/architecture.md` |

Làm trên nhánh riêng. Mỗi bước dừng lại cho bạn xem trước khi sang bước sau. Bước 5 chỉ làm khi bạn đã dùng bản mới và đồng ý.
