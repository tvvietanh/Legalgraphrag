# Chẩn đoán kết nối và củng cố batch chạy dài

## Mục tiêu và quyền thực hiện

Rà lỗi đã gặp, sửa client/checkpoint và kiểm tra đường gửi nhận để tiếp tục
đợt 500 hồ sơ đã duyệt. Không reset ledger 10M, không gửi lại request chưa
rõ, không thêm model/critic, không push/upload. Phép thử sinh nội dung dùng
ba hồ sơ chưa gửi của batch đầu, sau đó thêm một hồ sơ mới để xác nhận
streaming, đều trong phạm vi 500 đã duyệt.

## Phân biệt lịch sử lỗi

| Lỗi | Bằng chứng có | Cách xử lý |
| --- | --- | --- |
| HTTP403/Cloudflare1010 cũ | Có mã HTTP và body | Trước đây đã sửa User-Agent khai báo ứng dụng thật |
| HTTP503 cũ | Có mã HTTP | Sự cố dịch vụ; lưu request ID, dừng POST, đối chiếu nhà cung cấp |
| HTTP524 mới | Có mã HTTP, CF-Ray, thời gian 125,229 giây | Cloudflare chờ origin quá lâu; thử streaming, không tăng timeout Python để che lỗi |
| URLError ở cbba:1393488 | Không còn nguyên nhân cấp thấp | Giữ uncertain và reservation; không kết luận bị chặn URL |
| Kết nối IPv6 hiện tại | Hai địa chỉ IPv6 đều timeout | Chọn IPv4 riêng trong client của ứng dụng |
| JSON/schema/dẫn chứng | Có HTTP response/content/usage | Phân loại dữ liệu riêng, không coi là lỗi đường truyền |

## Phép đo thực tế

DNS trả hai IPv6 trước hai IPv4. Lần đầu, hai phép nối IPv6 đều hết 8 giây;
phép đo lặp lại đều hết 4 giây. IPv4 TLSv1.3 thành công khoảng 0,15–0,19 giây
ở cả hai địa chỉ, xác minh certificate theo đúng hostname.

GET catalog tự chọn family mất 30,328 giây. Sau chọn IPv4, ba GET độc lập
mất 0,345; 0,291; 0,282 giây, đều thấy 12 model. Tool chẩn đoán chạy lại
cho kết quả tương tự: IPv6 timeout, IPv4 TLS thành công, catalog 0,260 giây.
Không thấy proxy được cấu hình trong phép kiểm tra này.

Đã tái hiện vấn đề IPv6 trên đường mạng của môi trường hiện tại. Đây là
bằng chứng giải thích một nguồn chậm/lỗi kết nối; không thể hồi cứu chắc
chắn nguyên nhân URLError cũ vì chi tiết đã mất. Không quy HTTP403/503
hoặc mọi lỗi tương lai cho IPv6. GET hoạt động cũng không chứng minh POST
sinh nội dung luôn hoạt động.

## Sửa code

- `ipv4_transport.py`: HTTPSConnection chỉ phân giải/kết nối AF_INET trong
  ứng dụng; giữ hostname HTTP/SNI, default TLS/certificate verification.
  Không monkeypatch socket toàn cục, hardcode IP, sửa Ubuntu/DNS/sysctl hay
  tắt IPv6/TLS ở hệ điều hành. DNS IPv4 vẫn được tra lại bình thường.
- `remote_model.py`: family mặc định auto để tương thích; profile XAI247 và
  runner chọn ipv4. Ghi thời gian chờ headers/đọc body, request ID/CF-Ray an
  toàn. Giữ phân loại nguyên nhân, phase, errno/verify_code; không giữ text
  lỗi tùy ý có thể chứa URL/key. Body lỗi đọc thất bại không che mất lỗi gốc.
- `remote_failures.py`: tách DNS, TLS certificate/TLS, timeout, reset,
  auth/forbidden/rate-limit/service HTTP và lỗi response. Không retry POST.
- `api_health.py`: kiểm catalog read-only trước khi chạy và trước mỗi batch;
  tối đa ba GET, nghỉ 1 rồi 2 giây; auth/forbidden/rate-limit/model thiếu dừng ngay.
  Hết lượt GET chuyển paused_service_health, chưa gửi POST tiếp theo.
- `batch_recovery.py`: chỉ lập plan tiếp tục lỗi transport đã ghi; giữ các
  ID hoàn thành/uncertain và khoản giữ. Nếu có raw response/usage phải phục
  hồi offline, không bỏ qua rồi gửi lại. Usage/model/source lỗi không được
  dùng lệnh skip để vượt qua. Audit không được ghi đã review request uncertain.
- Runner lưu quyết định resume và budget trước resume, kiểm nguồn như cũ;
  status có lock `runner_active` để phân biệt còn worker hay chỉ checkpoint.

Socket timeout vẫn là timeout thao tác, không phải deadline tổng. POST đầu
qua IPv4 mất 105,581 giây; gần hết thời gian là chờ response headers, body
đọc gần như ngay. Sau khi đường mạng thông, LLM/gateway vẫn có thể xử lý
lâu; không coi mọi request hơn một phút là hỏng kết nối.

## Lệnh vận hành

Từ workspace gốc, các lệnh không sinh nội dung:

```bash
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
bash .worktrees/office-khang/scripts/run-extraction-500.sh health
bash .worktrees/office-khang/scripts/run-extraction-500.sh diagnose
```

Chỉ khi dừng do transport, xem `plan-resume` để biết ID sẽ bỏ qua và khoản
giữ không bị giải phóng. `resume-first` gửi tiếp các ID chưa thử trong batch
đầu; `continue` chạy tiếp đến phạm vi 500 sau gate nguồn. Đây là lệnh có thể
phát sinh phí, cần nằm trong quyền đã duyệt; không tự chạy khi mở repo.

```bash
bash .worktrees/office-khang/scripts/run-extraction-500.sh plan-resume
bash .worktrees/office-khang/scripts/run-extraction-500.sh resume-first
bash .worktrees/office-khang/scripts/run-extraction-500.sh continue
```

Chạy dài không phụ thuộc terminal: dùng `start` (có phí model khi worker
qua gate). Wrapper dùng nohup và log trong thư mục run, không tạo service
hệ thống. `status` mới xác nhận worker thực sự giữ lock; PID file chỉ là
thông tin tham khảo. Runner lock chặn hai worker gọi model đồng thời.
`stop` tạo yêu cầu dừng sau request hiện tại, không kill request hoặc xóa
khoản giữ. Wrapper không tự xóa stop-file hay vượt checkpoint lỗi.

```bash
bash .worktrees/office-khang/scripts/run-extraction-500.sh start
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
bash .worktrees/office-khang/scripts/run-extraction-500.sh stop
```

Lượt chẩn đoán này chưa gọi start cho 494 ID còn lại. Đã kiểm shell syntax;
nhánh detached được chuẩn bị, chưa thử bằng một đợt sinh nội dung nền.

Không chạy prepare để tạo lại các request cũ, không xóa ledger/response để
né trùng. Không tự retry POST chưa rõ kết quả vì có thể đã được xử lý/tính
phí; cách này phù hợp nguyên tắc retry non-idempotent của
[RFC9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2).
Thông tin lỗi Python dựa trên
[urllib.error](https://docs.python.org/3/library/urllib.error.html).

## Kết quả xác nhận

377 unit tests offline đạt; có fixture cho lỗi DNS/TLS/HTTP, bảo toàn key,
IPv4/TLS verification, socket failover, GET backoff, chặn POST retry và gate
audit/uncertain. Đã chạy thật CLI diagnose, status và GET qua IPv4.

## Kết quả POST thật và streaming

| Hồ sơ mới trong đợt 500 | Chế độ | HTTP/usage | Thời gian | QC dữ liệu |
| --- | --- | --- | --- | --- |
| cbba:549984 | IPv4, non-stream | Thành công, 4.292 token | 105,581 giây | technical_pass |
| cbba:1498241 | IPv4, non-stream | Thành công, 6.324 token | 115,166 giây | unsupported_literal, giữ output lỗi riêng |
| cbba:1758369 | IPv4, non-stream | HTTP524, usage chưa rõ | 125,229 giây | request_uncertain |
| cbba:161185 | IPv4, SSE | Thành công, 3.986 token | 87,238 giây | technical_pass, còn cờ |

524 có CF-Ray `a6173c24fd070991-HKG`. Theo
[Cloudflare Error524](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-524/),
proxy đã kết nối origin nhưng chưa nhận phản hồi kịp; timeout mặc định trong
tài liệu hiện tại là 125 giây. Con số đo được khớp tình huống này. Không thể
sửa giới hạn phía dịch vụ bằng cách tăng timeout của máy người dùng.

Phép SSE nhận headers/content đầu ở 55,057 giây, tiếp tục đọc 32,171 giây,
1.319 chunk, có `[DONE]` và usage đầy đủ. XAI247 có hỗ trợ streaming trong
phép thử này. Đây chưa phải bằng chứng mọi hồ sơ dài đều ổn: nếu origin
không flush dữ liệu trước giới hạn hoặc ngắt quá lâu, vẫn có thể gặp 524;
cần nhà cung cấp xử lý queue, flushing/heartbeat hoặc giới hạn proxy.

`sse_response.py` ghép content thành JSON, yêu cầu model/finish/DONE và usage
hợp lệ. Luồng thiếu usage hoặc đứt không được tự coi là thành công. Giữ raw
SSE và content; adapter có ghi prefix dần để giảm mất dữ liệu khi gián đoạn.
Chế độ stream yêu cầu include_usage; nếu server trả JSON non-stream thì ghi
nhãn fallback, không gửi POST khác để thử lại. Fingerprint ledger không đổi
theo transport để không vô tình gửi lại hồ sơ uncertain chỉ vì đổi sang SSE.
Profile XAI247 và lệnh first/resume-first/continue trong wrapper dùng SSE;
Python CLI trực tiếp cần `--stream`. Không có tự đổi sang model khác.

## Trạng thái sau sửa

Đợt 500 đã thử 6 ID: 3 technical_pass (có thể có cờ), 1 validation_failed,
2 request_uncertain. 494 ID chưa gọi API, gồm 486 ready và 8 input_blocked.
Runner đang `paused_at_batch_boundary`, không có worker chạy. Gate nguồn
đã đối chiếu 3 output nhận được và ghi rõ 2 ID uncertain bị loại khỏi review;
không gán chúng là đã review, không nghiệm thu graph chính thức.

Riêng công việc chẩn đoán phát sinh 14.602 token có usage; request524 còn
giữ reservation 17.141 token. Toàn đợt 500 hiện có usage 20.907 token và hai
khoản giữ uncertain tổng 31.772 token, không phải phí đã xác nhận. Ledger
chung accounted245.243, còn9.754.757/10M; không xóa/reset bất kỳ khoản giữ nào.

383 unit tests offline đạt tại thời điểm xác nhận SSE; bộ kiểm tra cuối
cùng là 384 tests, gồm cả trường hợp provider bỏ qua cờ streaming. Không push/upload.
Phần client đã sửa và đã có đường chạy SSE thực; sự ổn định dài hạn của
dịch vụ vẫn cần theo dõi khi chạy tiếp, không cam kết từ một mẫu SSE.

File local: `transport-diagnostic-current.json`, `ipv4-health-checks.json`,
`network-diagnostics/`, `health-checks.jsonl`, `resume-decisions/` trong
`data/runs/kb-extraction-500-v001/`. Khi lỗi mới có `transport-error.json`;
khi có response thì `metadata.json` ghi timing/request ID và usage.
