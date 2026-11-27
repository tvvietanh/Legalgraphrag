# Thỏa thuận chạy tự động đến KB và agent

## Vấn đề

Cần tiếp tục goal khi Codex reset lúc 23:12; kích hoạt lại lúc 23:13 giờ Việt
Nam. Không làm benchmark trong đợt này. Đăng nhập Codex còn hiệu lực; môi
trường máy còn khoảng 13GB trống lúc thiết lập. Đây không phải cam kết máy
sẽ không sleep hoặc còn mạng suốt đêm.

## Hướng của người dùng

Chạy ngay, khi chạm limit thì đợi reset và tiếp tục. Cho phép tự tổ chức
10M token API tổng input/output, commit từng phần, push office-khang và
upload dữ liệu mới vào draft/ HF. Không merge main, không đổi official/.
Phần chưa chắc gắn ID/trường/vị trí nguồn để sáng review và sửa đúng phần.
Yêu cầu file .sh setup, chạy và undo/clean.

## Gợi ý và thống nhất thực hiện

Dùng supervisor local, resume đúng session hiện tại, không tạo nhiều worker
hoặc sub-agent. Giữ sandbox workspace-write và cơ chế auto-review; không
bypass bảo vệ, không cài service/cron, không sửa OS hoặc quyền toàn máy.
Mỗi lượt có structured result, checkpoint và artifact. Hết quota Codex thì
đợi reset đã biết; sau đó retry thưa 30 phút, không vượt hạn mức. Nếu cùng
session đang bận, đợi; nếu API/Git/HF lỗi ngoài hoặc thiếu bằng chứng thì
ghi blocked, không đốt token bằng retry vô hạn.

## Script và lệnh

Từ root repo gốc, thêm tiền tố .worktrees/office-khang/ trước scripts/.
Nếu đang trong worktree office-khang thì dùng trực tiếp như bên dưới.

```bash
bash scripts/setup-kb-autonomous.sh
bash scripts/run-kb-autonomous.sh check
bash scripts/run-kb-autonomous.sh schedule
bash scripts/run-kb-autonomous.sh status
bash scripts/undo-kb-autonomous.sh stop
# Chờ status không còn giữ lock, rồi mới dọn marker:
bash scripts/undo-kb-autonomous.sh clean
```

start chạy ngay, schedule hẹn một lần lúc 23:13 gần nhất giờ Việt Nam.
Lúc thiết lập, lịch là 23:13 ngày 27/11/2026 (UTC+7). schedule và start
không chạy song song: có lock supervisor; cùng session được resume cụ thể.
Lệnh schedule chỉ gửi yêu cầu; phải xem status và supervisor_lock_held để
xác nhận có tiến trình sống. Lịch phụ thuộc máy còn bật và không sleep.
Không gọi script P0–P4 cũ: cấu hình cũ dừng ngày 23/11 đã hết hạn.

STOP chỉ dừng process con do supervisor tạo. clean từ chối khi còn lock;
chỉ xóa marker của supervisor, giữ output/log/budget/credentials và code.
Không có thiết lập OS nào cần hoàn tác. Muốn hoàn tác code đã chia sẻ dùng
Git revert sau khi chọn commit, không đưa vào clean tự động.

## Kiểm tra và giới hạn

323 tests offline đạt sau khi thêm ledger và supervisor; bash -n đạt cho
các wrapper; setup xác nhận Codex đã đăng nhập bằng ChatGPT. Chưa xác minh
lượt resume tại 23:13 đã thực chạy trước khi tới giờ. Cấu hình không vượt
Codex limit, không cam kết tự thức máy hoặc hoạt động sau shutdown.

Pilot API hiện bị HTTP403; đã ghi pending, không tự gửi lại generation.
Reset Codex không sửa API403. Hệ thống chưa có KB ba tầng hoàn chỉnh;
chỉ dừng complete khi có completion-audit đối chiếu scope, ba graph, agent,
tests, budget, review index và publication với artifact thật và hash.
Hash đúng không tự chứng minh nội dung pháp lý: vẫn phải kiểm count/quan hệ/
nguồn và runtime; không dùng fixture để tuyên bố mô hình thật đã chạy.
