# Chạy tiếp đợt 500 sau sửa kết nối/request

## Quyền và điểm bắt đầu

Người dùng yêu cầu tiếp tục sửa kết nối/request và chạy các phần còn lại
của cohort500. Giữ nguyên 500 ID, input đã pin, GPT6.1-Sol, IPv4 + SSE,
batch5 chạy tuần tự và ledger chung10M. Không gửi lại cbba:1393488 hoặc
cbba:1758369: hai kết quả uncertain và khoản giữ vẫn còn nguyên.
Không thêm critic, benchmark, push Git hay upload dữ liệu.

Lúc tiếp tục: đã xử lý6ID, usage20.907token; còn494ID chưa gửi, gồm486ready
và8input_blocked. Gate batch đầu đã ghi riêng3output đối chiếu và2uncertain,
không coi uncertain là đã kiểm chứng. Toàn bộ output vẫn là candidate.

## Khởi chạy và sửa launcher

GET health qua IPv4 thành công, thấy model cần dùng trong catalog12model.
Không có stop-file, checkpoint cho phép tiếp tục.

Lần thử nohup trong công cụ exec không giữ child sau khi lệnh ngoài kết
thúc: lock không được giữ, log trống. Không tính đây là worker chạy và không
phát sinh request từ lần thử này. PID namespace-local đã được chuyển vào
launch-attempts, không dùng nó để điều khiển process trên host.

Đã chạy worker bằng exec session được quản lý với lệnh continue. Status xác
nhận runner_active=true, checkpoint chuyển running và có raw SSE được ghi
dần. Worker thực tế này tiếp tục dùng nguyên cấu hình đã sửa.

Wrapper được bổ sung `start --foreground`, giữ process trong managed session
và tee log vào worker.log. Kiểm thử fixture xác nhận log và exit code lỗi
được truyền ra đúng, không gọi API. Tổng385unit tests đạt. AGENTS.md lưu
quy ước không dùng thông báo/PID đơn thuần làm bằng chứng worker còn sống.

```bash
# Trong môi trường exec cô lập, giữ đây là long-running managed session:
bash .worktrees/office-khang/scripts/run-extraction-500.sh start --foreground

# Chỉ kiểm tra, không khởi chạy thêm worker:
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
```

Trong terminal thông thường của người dùng vẫn có start dùng nohup. Lock
runner chặn các worker trùng; đừng mở thêm worker khi status đã active.

## Kết quả quan sát ban đầu

cbba:1883554 đã nhận HTTP/SSE hoàn chỉnh, DONE/usage hợp lệ, 5.188token,
105,731giây. Dữ liệu bị gắn unsupported_literal nên giữ riêng; runner tiếp
tục ID mới, không gửi lại hoặc nhầm đây là lỗi mạng. Headers/content đầu
khoảng64,93giây, body đọc tiếp40,79giây. Đã quan sát raw SSE/content ghi
trên disk trong lúc request chưa kết thúc.

Mốc quan sát 13:44 ngày28/11/2026 giờ Việt Nam: đã nhận5response mới, tổng
20.939token thêm. Tất cả có SSE/DONE/usage hợp lệ và file validation. Trong
đó2technical_pass,3validation_failed do unsupported_literal; chưa có lỗi
kết nối mới trong5lượt đã hoàn tất. Batch2 đã đủ5ID (gồm1ID chạy ở lượt
xác nhận trước), kết quả3technical_pass/2validation_failed. Batch3 đang chạy.
Usage toàn cohort ở mốc này41.846token; đây là usage đã nhận, chưa tính
request đang chờ. Kiểm tra SQLite read-only xác nhận vẫn đúng2request
uncertain của cohort, khoản giữ tổng31.772token không bị xóa/gửi lại.
File continuation-observation.json lưu bằng chứng của mốc quan sát.

Đây là ghi nhận ban đầu của lượt tiếp tục, không phải báo cáo hoàn thành
500ID. Trạng thái hiện tại và số lượng mới lấy ở summary/checkpoint/status.
Khi lỗi dịch vụ/usage/budget thì dừng và giữ kết quả chưa rõ; lỗi schema/
dẫn chứng được gom vào error-batch, không tự gọi lại model để sửa.

## File kiểm tra

Workspace gốc `data/runs/kb-extraction-500-v001/`:

- summary.json/checkpoint.json: tiến độ, usage, budget, điểm tiếp tục.
- responses/cbba-ID/: raw-response.sse, raw-content.txt, output.json,
  validation.json và metadata.json.
- error-batch.json: các kết quả lỗi/có cờ; giữ nguyên source/output gốc.
- health-checks.jsonl: health GET trước batch; managed-session.json: thông
  tin tham khảo phiên exec. Lock trong status mới xác nhận worker đang chạy.

Code nằm trong worktree office-khang. Dữ liệu local trên không đưa vào Git.
