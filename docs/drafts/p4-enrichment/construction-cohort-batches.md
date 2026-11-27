# Cohort xây KB và batch tuần tự

Ủy quyền mới cho phép chạy đến 05:00 ngày 28/11/2026 giờ Việt Nam, tối đa
5 hồ sơ mỗi batch, tuần tự; chỉ commit local, không benchmark hoặc push.
Output vượt cap được ghi cảnh báo, vẫn kiểm usage hợp lệ và tổng ngân sách.
Không retry request đã thử hoặc giải phóng khoản giữ chưa rõ kết quả.

`prepare-construction-cohort.py` đọc toàn bộ 279.464 hồ sơ từ bản Task7
local có manifest/hash. Kết quả có 211.938 hồ sơ đủ điều kiện; loại 20.413
hồ sơ thiếu input, 38.394 vượt giới hạn byte, 8.718 có reference không hợp
lệ/chồng lấn và 1 pilot đã chạy. Chọn hash thấp nhất trong mỗi shard × nhóm
độ dài tình tiết, tổng 48 hồ sơ. Giới hạn tình tiết 12.000 byte UTF-8 và quyết
định 8.000 byte, không cắt ngầm. Việc loại được tính theo thứ tự điều kiện,
không phải các tập lỗi độc lập. Cohort này phục vụ construction, không đại
diện corpus, chưa có split chốt và không được tuyên bố benchmark-safe.

Lần chuẩn bị v001 dừng trước API vì phát hiện span chồng lấn. v002 kiểm điều
kiện span trước chọn mẫu và kiểm hash/span nguồn cho mọi hồ sơ được chọn.
Corpus nguồn giữ nguyên; thống kê không đồng nghĩa LLM đã xử lý corpus.

`run-construction-batch.py` xử lý hai input tách biệt, dùng ID đoạn và giữ
wire/canonical response riêng. Mỗi request qua `ControlledModel` đọc lại
authorization, checkpoint, STOP, deadline và dùng duy nhất ledger của run.
Response cache lưu usage, model/revision và metadata cap; lỗi giữ reservation
chưa rõ kết quả. Lỗi dịch vụ dừng với blocked_external, không tự retry.
Không có revision trọng số do provider công bố thì ghi null và giới hạn đó.

Pending JSONL gắn review_id ổn định theo hồ sơ/trường, subject_id, field,
source_id, hash, span Unicode và dòng. Mọi mục vẫn candidate, verified=false;
kiểm schema/span chỉ là QC kỹ thuật, không duyệt ngữ nghĩa hoặc pháp lý.

347 tests offline đạt sau bổ sung kiểm STOP/deadline/revocation trước API,
từ chối ledger khác và lưu/account usage khi cảnh báo cap. Các test dùng
dữ liệu tổng hợp và không gọi dịch vụ. Kết quả batch thật nằm local tại
`data/runs/kb-autonomous-v001/construction-batch-001/`; đọc summary trước
khi chạy batch tiếp theo, không dựa vào tài liệu này để suy trạng thái API.

## Kết quả chạy thật và điểm dừng

Batch 001 dừng QC ở request đầu: schema tái dùng còn cố định case_id pilot,
provider trả đúng ID sai đó. Đây là lỗi chuẩn bị input; giữ nguyên wire,
quarantine kết quả và ghi pending tại trường /case_id, không gọi lại hồ sơ.
Đã sửa bind schema theo case_id input, thêm regression test và lưu schema
của từng request. Usage 4.872 token vẫn tính vào ledger dù output bị loại.

Batch 002 dự kiến 4 hồ sơ khác. Features của hồ sơ đầu đạt 11 mục/11 span,
usage 3.722 token; canonical readback và pending coverage đạt. Request decision
sau đó nhận HTTP 503, không có usage: giữ nguyên reservation 14.262 token và
dừng API với blocked_external. Chưa xử lý 3 hồ sơ còn lại trong batch; chưa
mở rộng cohort. Không tự chạy lại request decision hoặc output đã đạt.

Ledger duy nhất ghi 64.150 token được hạch toán: 19.169 usage của request
thành công và 44.981 reservation chưa rõ kết quả (gồm các khoản giữ lịch sử).
Con số này không phải tổng token đã tiêu thụ thực tế. Giới hạn vẫn 10M;
không giảm/xóa khoản giữ cũ. Request mới trong lượt này có 8.594 usage đã
báo và 14.262 reservation chưa rõ; không có cảnh báo vượt cap ở output đạt.

Chưa có graph mới, embedding/community thật hoặc lượt reasoning ba vai trò
mới trong lượt này. Candidate chưa semantic-verified; không có completion
audit passed. Không benchmark, merge main, push hoặc upload dữ liệu. Cần xử
lý HTTP 503 phía dịch vụ và kiểm trạng thái request chưa rõ trước khi duyệt
tiếp; reset Codex không giải quyết được lỗi dịch vụ.
