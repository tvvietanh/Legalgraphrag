# Sửa lỗi XAI247: định danh HTTP client

## Bằng chứng và nguyên nhân

Ngày 27/11/2026, GET /models trả403 với JSON error_code=1010,
error_name=browser_signature_banned. Phản hồi Cloudflare nêu client signature
bị chặn. Chỉ header Server: cloudflare trước đó chưa đủ kết luận; JSON lỗi
cụ thể mới xác định được loại chặn. Không có bằng chứng key sai từ kết quả này.

[Tài liệu Cloudflare Error 1010](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/)
nêu Python urllib mặc định có thể bị Browser Integrity Check nhận là client
không phải browser, và khuyến nghị gửi User-Agent mô tả ứng dụng thật.
Không cần giả User-Agent trình duyệt hoặc thay đổi bảo vệ của website.

## Thay đổi

remote_model.py gửi User-Agent: vnlegal-graphrag/0.1 cho cả GET catalog và
POST chat. Giữ nguyên URL, Bearer auth, kiểm TLS, chặn redirect và quota.
Không xoay IP, proxy, giả trình duyệt hoặc vượt challenge. Không thay khóa.

## Kiểm tra và giới hạn

Một lần GET thật sau sửa đã thành công: catalog_read, 12 model,
gpt-6.1-sol có trong danh sách, generation_called=false.
Hai unit test kiểm header trên cả GET/POST bằng transport mock; tổng
325 tests offline đạt. POST thật sau sửa chưa được kiểm tra trong lượt này.
Không coi catalog200 là chứng minh LLM inference hoặc mọi model đều dùng được.

Lần pilot trước vẫn giữ 11.398 token dự phòng vì không có usage/response;
không xóa khoản giữ chỉ vì catalog đã hoạt động. Checkpoint local được cập
nhật để lượt chạy hẹn giờ không tiếp tục coi catalog403 là hiện trạng.
Người dùng yêu cầu chỉ commit local, chưa push trong lượt sửa này.
