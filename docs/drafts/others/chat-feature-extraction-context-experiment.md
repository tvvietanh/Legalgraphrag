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

Đã chạy5hồ sơ với10POST, output và usage ở data/runs/context-comparison-v001/
workspace gốc. AB2/5đạt QC; AB+C3/5đạt QC. AB35.034token, C thêm48.358token,
tổng83.392 và tốn2,38lần AB. 357 tests offline đạt. Không retry request lỗi.

C có sửa một số diễn đạt/quan hệ nhưng vẫn có lỗi và một output JSON sai;
không đồng nghĩa ngữ nghĩa tốt hơn toàn diện. Literal từ nguồn OCR và giới
hạn schema gây một số lần fail; cần phân biệt với bịa tình tiết. Nhận xét
sơ bộ khi đọc nguồn chưa phải gold. Đếm item/evidence hoặc điểm do cùng
LLM tự chấm không đủ chứng minh đầy đủ/đúng nghĩa.

Đã có view X/Y, rubric và19QCpending gắn field/vị trí nguồn để người dùng
kiểm. Chưa chọn phương án thắng cuối; gợi ý AB làm baseline, cân nhắc C có
điều kiện sau review, chưa mở rộng đại trà. Không benchmark, không khởi
động lịch cũ, chỉ commit local. Báo cáo chi tiết:
[so sánh phương án](../p4-enrichment/context-extraction-comparison-v001.md).
