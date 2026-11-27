# Ngân sách API cho đợt KB tự động

Người dùng duyệt tối đa 10.000.000 token input+output cho toàn đợt, được tự
tổ chức, chưa benchmark. Được tiếp tục với candidate và review_id để sáng
người dùng sửa từng phần. Đây là quyền mới hơn các gate pilot trước đó.

TokenLedger dùng SQLite, giao dịch khóa khi reserve. Mọi request phải ghi
reserve trước khi gửi mạng; ID hash role/model/payload/output cap chặn gọi
trùng sau restart. Reserve bảo thủ theo byte UTF-8 + 4096 overhead + output
cap; không phải tokenizer hoặc hạn mức tài khoản phía provider. Khi usage
hợp lệ, ghi actual total input+output. Nếu lỗi/không rõ usage, giữ khoản dự
phòng và không tự retry. Không thể bảo đảm số token do provider tự chèn;
phát hiện vượt reservation phải dừng và đối soát, không bỏ qua ledger.

Ledger duy nhất: data/runs/kb-autonomous-v001/token-ledger.sqlite3 trong
workspace gốc. Không xóa ledger khi clean, không tạo ledger mới để chạy tiếp.
Model pilot gpt-6.1-sol, đúng hai loại request features/decision độc lập,
output cap 2048 mỗi request. Phần còn lại đo pilot/QC trước mở rộng cohort;
không nói 279.464 hồ sơ đã được enrich bằng LLM trong ngân sách 10M.

Kết quả đầu: tests ledger đạt, đã thử features nhưng không có phản hồi/usage;
giữ 11.398 token dự phòng, không gọi decision. Catalog GET kiểm độc lập
HTTP403 cả sandbox và lần cấp quyền mạng; metadata server Cloudflare,
access_denied. Không dùng thủ thuật vượt kiểm soát truy cập. Chưa xác nhận
đã tiêu thụ 11.398 token, chưa có output LLM hay Fact Graph mới.

Checkpoint, pending.jsonl và validation nằm trong data/ local, không Git.
review_id api-access-001 và api-request-uncertain-001 xác định đúng phần
cần xử lý; pending của request gắn source/field/dòng 61–65 tương ứng.
