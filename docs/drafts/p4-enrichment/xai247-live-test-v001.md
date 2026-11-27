# Kiểm thử API thật trước khi duyệt chạy tự động

## Phạm vi được giao

Người dùng yêu cầu test API trước khi duyệt chạy tự động. Đã dừng scheduler
và kiểm handle cũ kết thúc exit0, lock=false; giữ STOP. Không tự bật lại.
Chỉ commit local, không push hoặc upload bộ output mới trong lượt này.

## Kết quả

| Test | Kết quả | Usage provider báo |
| --- | --- | --- |
| GET catalog | 12 model, có gpt-6.1-sol | Không generation |
| POST JSON tổng hợp | Đúng JSON, schema đơn giản đạt | 198 |
| POST features pilot thật | 11 mục/11 evidence, schema/span/ID đạt | 3.271 |
| POST decision pilot thật | Client từ chối: output 2.258 > cap 2.048 | 3.646 |

Tổng đợt test: 3 request POST, 7.115 token provider báo (3.110 input, 4.005
output), không retry. Tổng output đợt 4.005 dưới cap tổng 4.224 nhưng request
decision riêng vượt cap của nó; không dùng tổng đợt để bỏ qua sai lệch này.
Chưa xác minh provider có phân loại reasoning token khác hoặc không hỗ trợ
max_completion_tokens như kỳ vọng. Chưa sửa thành max_tokens khi chưa có
bằng chứng/đối chiếu hợp đồng. Không tắt guard chỉ để coi request thành công.

Features có 11 mục nhưng cả 11 evidence đều trỏ toàn input, chỉ một span
phân biệt. Đúng offset không đồng nghĩa dẫn chứng đủ hẹp hoặc ý nghĩa đã
được review. Nên trích đoạn hỗ trợ từng ý ngắn hơn, giữ source và JSON gốc.
Output vẫn candidate/verified=false, chưa dùng làm gold hoặc graph production.

## Đọc kết quả

Local: data/runs/kb-autonomous-v001/live-api-tests-v001/review.md,
summary.json, quality-review.json, smoke.response.json, features.response.json.
Không có decision output được chấp nhận. Không đưa hồ sơ hoặc response thật
vào Git. Pending bổ sung 11 ID evidence và live-v001-output-cap-001 trong
data/runs/kb-autonomous-v001/pending.jsonl; mỗi mục có field/span/dòng nguồn.

Ledger vẫn giữ 11.398 token của thử nghiệm cũ chưa rõ kết quả và khoản
reserve của request decision bị từ chối; tổng accounted hiện 25.567.
Đây là hạch toán bảo thủ, không phải bằng chứng đã bị tính phí từng đó.
Không xóa khoản giữ hoặc gửi lại payload chưa rõ kết quả một cách tự động.

## Kết luận và bước tiếp

Kết nối/auth và JSON generation hoạt động sau sửa User-Agent. Chưa đủ
bằng chứng để duyệt unattended KB: cần sửa độ hẹp evidence và xác minh cap
provider trước một đợt test mới có giới hạn. Scheduler đang dừng, chờ người
dùng duyệt; goal KB chưa hoàn thành. Bộ unit tests offline 325 đạt; plan
của test-xai247-live.py không gọi mạng khi không có --allow-paid-api.
