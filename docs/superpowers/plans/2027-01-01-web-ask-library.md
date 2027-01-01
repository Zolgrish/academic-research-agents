# Giao diện web, bước 3: trang Ask và Library

> Làm trực tiếp trong một phiên. Phần logic viết test trước. Không commit khi người dùng chưa yêu cầu.

**Mục tiêu:** hỏi kho paper và xem, lọc, xóa kho trên giao diện mới, đủ chức năng như Streamlit.

**Thiết kế:** [2026-12-31-web-frontend-design.md](../specs/2026-12-31-web-frontend-design.md), mục "Trang Ask" và "Trang Library".

## File

| File | Việc |
|---|---|
| `src/utils/knowledge_base.py` | Nguồn của câu trả lời có thêm `id`, để mở được bản phân tích; `[1, 2]` cũng tính là trích dẫn |
| `web/src/library.ts` | `paperFacts(document)`, `arxivLink(id)`, `filterPapers`, `takeEvents(buffer)` cho SSE. Không đụng tới React, có test |
| `web/src/api.ts` | `listPapers`, `deletePapers`, `getStatus`, `ask` (đọc SSE bằng `fetch`, vì `EventSource` không gửi được POST) |
| `web/src/Source.tsx` | Thẻ nguồn, cột bên phải và khung trượt trên điện thoại, dùng chung cho ba trang |
| `web/src/Review.tsx` | `Cited`: chữ có trích dẫn kèm nguồn, dùng cho bài tổng quan và câu trả lời |
| `web/src/pages/Ask.tsx`, `Library.tsx` | Hai trang mới |
| `web/src/main.tsx` | Thanh điều hướng; giữ các câu hỏi để sang trang khác không mất |

## Quy tắc dễ sai

1. Số nguồn của một câu trả lời có thể nhảy cóc (`[1]`, `[3]`), vì API bỏ các paper không được trích.
2. Khi câu trả lời đang viết thì chưa biết nguồn: `[1]` để nguyên chữ, thành nút khi viết xong.
3. Mảnh SSE có thể bị cắt ở bất kỳ đâu, kể cả giữa một ký tự.
4. Năm và điểm bằng 0 nghĩa là không có, không hiện "0/10".
5. Chỉ câu đã trả lời xong mới lưu trong tab. Câu lỗi hiện lý do và nút hỏi lại.

## Kiểm tra

- Vitest và `unittest` cho các quy tắc trên.
- Trình duyệt, với bản sao kho paper thật trong thư mục tạm: kho trống, đang có lượt chạy, lỗi, xóa, 1280px và 375px, bàn phím.
- Một câu hỏi thật với Ollama.
