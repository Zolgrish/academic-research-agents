# Giao diện web, bước 4: demo tĩnh

> Làm trực tiếp trong một phiên. Phần logic viết test trước. Không commit, không đưa lên mạng khi người dùng chưa yêu cầu.

**Mục tiêu:** một bản build xem được mà không cần API, model hay khóa, phát lại các lượt thật đã ghi.

**Thiết kế:** [2026-12-31-web-frontend-design.md](../specs/2026-12-31-web-frontend-design.md), mục "Bản demo tĩnh".

## File

| File | Việc |
|---|---|
| `src/api/export.py` | `python -m src.api.export --runs ID... --ask "..." --out web/demo`: chép các lượt được chọn, hỏi thật từng câu một lần, lưu kho paper |
| `web/demo/` | Bản ghi: `runs.json`, `runs/<id>.jsonl`, `answers.json`, `papers.json` |
| `web/src/playback.ts` | `playback(events, elapsed) -> {events, now, ended}`. Không đụng tới React, có test |
| `web/src/api.ts` | `DEMO`, và đọc bản ghi thay cho API khi build với `--mode demo` |
| `web/src/pages/*`, `main.tsx` | Nhãn trên đầu trang, "Skip to result", "Play again", câu hỏi có sẵn, kho chỉ xem |

## Quy tắc dễ sai

1. Lệnh xuất kiểm tra mọi thứ trước rồi mới ghi. Thấy `result_tables`, đường dẫn trên máy, khóa hay mã tổ chức Groq, hoặc một câu hỏi bị lỗi, thì dừng và không ghi gì.
2. Phát lại khoảng 30 giây theo đúng tỉ lệ, nhưng mỗi bước hiện ít nhất 0,9 giây. Nếu không, lần Critic chấm điểm (1 đến 6 giây thật) chỉ lóe lên vài phần mười giây.
3. Đồng hồ chạy theo thời gian đã ghi, nên lúc xong nó hiện thời gian thật của lượt đó.
4. Máy đặt `prefers-reduced-motion` vẫn phát lại, vì đó là nội dung chính và có nút bỏ qua. Chỉ tắt phần vẽ đường và nhấp nháy.
5. Bản thường không được chứa bản ghi của demo, bản demo không được gọi `/api`.

## Kiểm tra

- `unittest` cho lệnh xuất, Vitest cho `playback`.
- Trình duyệt, bản build demo phục vụ từ một thư mục con như GitHub Pages: phát lại, bỏ qua, phát lại từ đầu, Ask, Library, 1280px và 375px.
