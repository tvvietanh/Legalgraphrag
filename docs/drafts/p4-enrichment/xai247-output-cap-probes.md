# Kiểm tra giới hạn output của XAI247

## Cơ sở đối chiếu

[Tham chiếu Chat Completions của OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
định nghĩa max_completion_tokens là giới hạn gồm output hiển thị và reasoning.
max_tokens là tham số cũ, không tương thích mọi model. XAI247 là bên trung gian;
tài liệu OpenAI không tự chứng minh họ hiện thực cùng hợp đồng. Không tìm thấy
tài liệu chính thức XAI247 giải thích cap trong lượt khảo sát này.

## Phép thử đã chạy

Hai request tổng hợp độc lập, cùng model yêu cầu gpt-6.1-sol, yêu cầu JSON dài
hơn cap để kiểm tra cắt output. Không có dữ liệu bản án trong hai request này.

| Tham số duy nhất được gửi | Cap | Completion provider báo | Reasoning báo | Finish reason |
| --- | --- | --- | --- | --- |
| max_completion_tokens | 32 | 441 | 32 | stop |
| max_tokens | 32 | 441 | 32 | stop |

Tổng usage 1.269 token. Cả hai bị client từ chối vì vượt cap, không dùng kết
quả làm output hợp lệ. Không tự chuyển sang max_tokens và không tăng cap
để biến probe thành pass. Tương quan reasoning=32 chưa đủ kết luận chính xác
provider đang áp tham số vào đâu; cần xác nhận hợp đồng từ nhà cung cấp.

## Code và giới hạn

remote_model.py hỗ trợ chọn rõ một trong hai tham số, không gửi cả hai và
không fallback tự động. Mặc định vẫn max_completion_tokens. response_metadata
lưu cap, usage, reasoning và finish_reason, không lưu token hay raw response.
Guard sau phản hồi vẫn chặn output vượt cap. Guard này không thể ngăn server
đã tạo và tính phí output trước khi client nhận; ledger không phải hạn mức
tài khoản phía provider. Không tuyên bố đã giải quyết cap tổng khi chưa có chứng cứ.

Fingerprint ledger giữ nguyên ID cho mặc định cũ, phân biệt rõ tham số khác;
không vô tình mở quyền retry request cũ chỉ vì sửa code fingerprint.
Kết quả thật ở data/runs/kb-autonomous-v001/output-cap-probes-v001/summary.json.

## Mẫu nội dung gửi nhà cung cấp

Tôi gọi POST /v1/chat/completions, model gpt-6.1-sol, không stream, n=1,
response_format=json_object. Trong hai request tổng hợp độc lập, lần lượt
gửi max_completion_tokens=32 và max_tokens=32. Cả hai response báo
completion_tokens=441, reasoning_tokens=32, finish_reason=stop.
Xin xác nhận tham số giới hạn tổng completion bao gồm reasoning và nội dung
hiển thị, cách tính usage và liệu endpoint có chuyển đổi tham số giới hạn
thành reasoning budget hay không. Tôi cần giới hạn server thực sự tôn trọng
trước khi chạy batch; không chỉ dừng client sau khi đã phát sinh token.

Không gửi API key, Authorization header, cookie, .env hoặc nội dung bản án.
Không tự gửi tin nhắn hỗ trợ từ công cụ; người dùng chọn kênh hỗ trợ phù hợp.
