# Thảo luận đặc trưng, ngữ cảnh và phản biện LLM

## Cập nhật: đợt 500 hồ sơ

Người dùng dừng thử nghiệm so sánh định dạng và duyệt một luồng duy nhất:
chuẩn bị input materials có segment, gửi từng hồ sơ, nhận JSON và tự kiểm
tra/phân loại. Đã duyệt 500 hồ sơ, batch 5, chạy tuần tự, cùng ledger 10M;
không yêu cầu người dùng đọc từng test. Chỉ trích diễn biến/đặc trưng trong
đợt này, chưa request decision hoặc critic. Input text/output JSON là lựa
chọn quy trình, không phải kết luận thắng từ thử nghiệm định dạng chưa đủ mẫu.

Đã chuẩn bị và kiểm offline 500 input/5.062 segment; chi tiết tại
[extraction-500-v001.md](../p4-enrichment/extraction-500-v001.md).
Gate đầu tiên là assistant đối chiếu 5 output với nguồn; không gọi LLM judge.
Output sai được giữ nguyên và gom cuối đợt; lỗi dịch vụ/usage/budget dừng
runner, không tự retry request chưa rõ kết quả. `technical_pass` không thay
nghiệm thu nội dung; số tiền/khối lượng/nhầm tên có thể chỉ được gắn cờ nghi ngờ.

Kết quả thực tế: chuẩn bị 500 input, sau rà bổ sung còn 492 ready/8 chặn;
API nhận 1 output kỹ thuật đạt nhưng còn cờ, request thứ 2 lỗi URLError và
chưa rõ usage. Dừng theo quy tắc đã thống nhất, không mở gate tiếp tục;
chưa hoàn tất 500 output. Usage đã biết 6.305 token, khoản giữ chưa rõ
14.631 token. Có báo cáo và checkpoint local; không push/upload.

## Khắc phục kết nối và chạy dài

Người dùng yêu cầu kiểm tra lỗi trước khi mở batch dài. Đã tái hiện IPv6
timeout trong khi IPv4 TLS/catalog nhanh; sửa trong client, không sửa mạng
Ubuntu. Sau đó tái hiện HTTP524 sau125giây: nguyên nhân này ở proxy/origin,
khác lỗi đường IPv6. Bổ sung log nguyên nhân, phase, timing/requestID,
health GET và resume giữ nguyên uncertain/ledger, không retry POST.

Ba POST xác nhận trong các ID chưa gửi của batch đầu có2HTTP thành công,
1HTTP524. Một POST mới bằng SSE thành công, có DONE/usage; wrapper dùng
IPv4+SSE cho các batch tiếp theo. Tổng đợt500 đã thử6ID, còn494 chưa gửi;
chưa khẳng định dịch vụ ổn định dài hạn. Xem
[api-transport-stability-v001.md](../p4-enrichment/api-transport-stability-v001.md).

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

## Thảo luận tiếp: định dạng và batch lỗi cuối đợt

Người dùng đề xuất so JSON/text theo token và độ ổn định cho cả input/output;
chuẩn bị prompt materials trước, chia batch, lưu hết response, gom lỗi riêng
để xử lý sau. Đây là đề xuất đang thảo luận, chưa duyệt một đợt API mới.

Gợi ý: tách lựa chọn input và output; đuôi file hoặc HTTP body JSON không
quyết định token của messages.content. Cân nhắc input text có ID/ngữ cảnh
gọn + output JSON tối giản để Python xử lý. So cùng nội dung với compact
JSON trước khi chốt, không khẳng định một định dạng luôn tiết kiệm hơn.
Chỉ đếm token chính xác khi biết tokenizer phù hợp; nếu chưa, ghi rõ ước
lượng và đối chiếu usage pilot. Tính cả token sửa lỗi, không chỉ lần đầu.

Lưu phản hồi trước parse/validate, nguồn và request_id/hash nhưng không
lưu Authorization/secret. Phân biệt lỗi định dạng, schema/ID, ngữ nghĩa,
truncated và dịch vụ. Lỗi nội dung gom cuối, lỗi dịch vụ/quota/auth thì
dừng/chờ phù hợp chứ không tiếp tục dồn request. Request chưa rõ kết quả
không tự gửi lại. Cap warning riêng không mặc nhiên là output hỏng.
