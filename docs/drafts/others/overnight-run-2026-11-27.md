# Ủy quyền chạy đêm ngày 27/11/2026

Người dùng đã duyệt chạy ngay, chờ reset nếu chạm hạn mức Codex rồi tiếp
tục lúc 23:13, dừng 05:00 ngày28/11/2026 UTC+7. Batch tối đa5 hồ sơ, tuần
tự, ledger chung10M input+output. Vượt cap request chỉ cảnh báo theo quyền
mới nhất; không bỏ hạch toán usage hoặc giới hạn tổng. Chỉ commit local,
chưa benchmark hoặc merge main. Đến deadline lưu checkpoint và báo phần
hoàn thành/còn thiếu. Supervisor kiểm deadline cả khi chờ và khi worker chạy.

## Sửa lỗi kích hoạt worker

Resume hội thoại TUI đang mở bị thread-store conflict: active writer.
Supervisor cũ đã dừng, không có batch KB thực chạy từ nó. Đổi sang codex
exec tạo một worker riêng theo checkpoint, tuần tự qua lock, không fork
agent con và không vượt hạn mức tài khoản. Giữ sandbox và auto-review,
chỉ thêm workspace gốc đã được phép để đọc/ghi data. Deadline vẫn05:00.
