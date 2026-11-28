# Thảo luận đặc trưng, ngữ cảnh và phản biện LLM

## Vấn đề

Người dùng nhận thấy features hiện tại giống tóm tắt vụ án. Bốn nhóm tự do
chưa có tiêu chí đủ/liên quan/không trùng rõ; field facts không bảo đảm sạch
truy tố/đề nghị hình phạt. Cần lưu các phiên thảo luận để dùng viết tài liệu.

## Hướng người dùng

Lưu các phiên quan trọng trong docs/drafts/others, tiếng Việt, tóm tắt thay
vì chép nguyên chat. Cập nhật skill để nhắc archive khi chưa được giao lưu.
Thử A+B và so sánh với C trên cùng5hồ sơ trước khi chọn cách làm.

## Gợi ý của assistant

A: prompt nêu tiêu chí liên quan, tách ý, chống lặp và không thêm tình tiết.
B: segment có liên kết ngữ cảnh, output gồm sự kiện/quan hệ và đặc trưng
ngữ nghĩa, dẫn chứng gắn nguồn. C: thêm request phản biện để sửa bỏ sót,
nhầm vai trò, lặp và dẫn chứng, có thể tốn thêm token hoặc tạo lỗi mới.

## Thống nhất và thiết kế so sánh

Người dùng đã giao thử nghiệm. Hai nhánh cùng5hồ sơ, cùng nguồn facts đã
lọc, cùng model; nhánh AB tạo extraction, nhánh C là AB + một bước phản
biện/refine trên đúng output AB và cùng nguồn. Đây là so sánh phần thêm
của C, không phải tuyên bố ba hệ thống độc lập hoặc benchmark nghiên cứu.
Dự kiến10request, không retry tự động, ledger10M chung không reset.
STOP của lịch cũ giữ nguyên; quyền test5hồ sơ mới không tự gia hạn lịch đêm.
Không dùng decision làm ngữ cảnh hoặc nhãn chấm cho features. Lọc theo rule
chỉ là candidate, phải lưu đoạn bị loại/lý do và không khẳng định hết leakage.

## Thí nghiệm và kết luận

Đang chuẩn bị input, schema, kiểm thử và rubric. Chưa có kết quả, chưa chọn
phương án thắng. Đếm item/evidence hoặc điểm do cùng LLM tự chấm không đủ
chứng minh độ đầy đủ/đúng nghĩa. Cần bảng review theo nguồn và giới hạn mẫu5.
