# Prompt mẫu cho Codex tài khoản khác

Sao chép nội dung sau khi clone nhánh office-khang và cấp quyền đọc dataset private:

```text
Bạn đang tiếp quản dự án LegalGraphRAG, nhánh office-khang tại
https://github.com/tvvietanh/Legalgraphrag/tree/office-khang.
Mục tiêu là hoàn thiện KB pháp luật hình sự và so sánh sáu phương án:
Naive Vector RAG, Naive Graph RAG, Graph+Agent1, Graph+Agent2,
Graph+Agent3, LegalGraphRAG (Graph+cả ba agents).

Trước tiên đọc AGENTS.md, conventions.md, BANGIAO.md,
config/kb-handoff-release.json và hai hướng dẫn kb-handoff-restore.md,
kb-handoff-next-steps.md trong docs/offices. Khảo sát cấu trúc mã hiện tại
trước khi sửa. Không dựa chỉ vào các README lịch sử hoặc file guide zip cũ.

Dùng HF private legalgraphrag-teamm/vn-legalgraphrag-data, đúng revision
và hash đã pin trong config để restore. Không tải hết279.464 hồ sơ.
Chỉ dùng auth local của tài khoản được cấp quyền; không yêu cầu gửi key
vào chat. Không sửa hệ điều hành, không dùng sudo, không cài global.

Extraction và BGE đang dừng theo quyết định bàn giao. Không khởi chạy lại
extraction, không gọi API trả phí hoặc tự đặt lại ledger/usage. Hoàn thiện
các bước kiểm chứng offline được mô tả, báo cho tôi kết quả restore,
563 unit tests, đồ thị thật và dev40 retrieval so với bản đóng băng.

Dữ liệu có6.451 technical_pass duy nhất: snapshot5.401 và1.050 pass mới.
KB hiện chỉ dùng652case+844điều luật, tất cả graph là candidate/unverified.
5.797 pass còn lại cần xử lý theo metadata/warning/group review; giữ cả
hai hồ sơ cbba:334160 và cbba:70512 trong lưu trữ nhưng loại khỏi KB.
Không xóa raw/response/deferred và không đặt verified=true để vượt gate.
Các checklist chưa duyệt cần con người xác nhận nội dung.

Sau khi báo cáo kiểm chứng, đề xuất các đầu việc tiếp theo dựa trên bảy
giai đoạn trong hướng dẫn. Chuẩn bị code/local integration và dev protocol;
muốn tiếp tục BGE, mở rộng KB với dữ liệu được duyệt hoặc gọi generation
thì nêu cấu hình, ảnh hưởng và xin quyết định theo phạm vi đã được giao.
Không chạy200test trước khi chốt corpus/models/protocol. Các agent4variants
hiện bị chặn vì graph chưa review; không tuyên bố đã benchmark đầy đủ.
Mọi thay đổi phải có output mới, provenance, hash và kiểm tra thích hợp;
không ghi đè snapshot hoặc discard thay đổi người dùng.
```
