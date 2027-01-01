# Giao diện web, bước 2: trang Research

> Làm trực tiếp trong một phiên. Phần logic viết test trước. Không commit khi người dùng chưa yêu cầu.

**Mục tiêu:** chạy và xem một lượt nghiên cứu trên giao diện mới, với mọi trạng thái trong thiết kế.

**Thiết kế:** [2026-12-31-web-frontend-design.md](../specs/2026-12-31-web-frontend-design.md), mục "Trang Research". **API:** [2026-12-31-web-api.md](2026-12-31-web-api.md).

**Ràng buộc:** chữ tiếng Anh, chỉ nền sáng, font đóng gói cùng app, màu tuyến chỉ dùng cho paper và luôn kèm số hoặc tên. Chưa có trang Ask và Library nên chưa hiện link tới chúng.

## File

| File | Việc |
|---|---|
| `web/src/run.ts` | `buildRun(events) -> Run`, `summarize(run) -> string`, `remarkCitations`. Không đụng tới React, có test |
| `web/src/api.ts` | Gọi API, `useRun(id)` theo dõi bằng `EventSource` |
| `web/src/RouteMap.tsx` | Bản đồ: bản ngang và bản dọc dùng chung một bộ tọa độ, kèm danh sách chữ cho trình đọc màn hình |
| `web/src/Review.tsx` | Bài viết, trích dẫn, cột nguồn |
| `web/src/pages/Home.tsx`, `RunPage.tsx` | Nhập chủ đề và các lượt cũ; một lượt chạy |
| `src/api/main.py` | Phục vụ `web/dist` nếu đã build |

## Quy tắc dễ sai

1. Màu theo thứ tự trong `papers_found`, số theo thứ tự trong `analyses`. Paper đầu bị rớt thì tuyến đỏ mang số 1.
2. Ga đang chạy là **paper đầu tiên chưa xong** của bước đó, vì pipeline làm lần lượt. Khi đã có `outcome` thì không ga nào còn chạy.
3. `[7]` khi chỉ có 3 nguồn thì giữ nguyên chữ.
4. `unverified` có thể không kèm sự kiện `critique`, khi node ném lỗi.
5. Chỉ `approved` có ga cuối đen đặc. Mọi kết thúc khác có bài đều kèm cảnh báo phía trên bài.
6. `EventSource` tự nối lại và có thể gửi trùng: bỏ sự kiện có `id` đã nhận. Đóng khi gặp `run_finished`.

## Kiểm tra

- Vitest: các quy tắc trên, và câu trạng thái cho từng `outcome`.
- Trình duyệt, server thật với nhật ký mẫu: mọi trạng thái, 1280px và 375px, bàn phím, tải lại giữa chừng, tương phản.
- Test Python cũ vẫn pass.
