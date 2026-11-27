# Dẫn chứng dùng ID đoạn — kết quả pilot

## Phạm vi và cách làm

Người dùng duyệt xử lý dẫn chứng và kiểm tra cap trước khi xét lại chạy tự
động. Scheduler vẫn stopped, STOP còn hiệu lực. Chỉ commit local.

segment_passage kiểm passage khớp TXT bất biến, chia theo dấu câu/xuống dòng
và giới hạn 240 ký tự mỗi mảnh, ưu tiên ranh giới khoảng trắng. Đây là mảnh
chọn evidence, không viết lại paragraph hoặc sửa từ trong nguồn. Mọi ký tự
không phải khoảng trắng đều được giữ trong các lát cắt có offset gốc.

Model chỉ chọn segment_ids. Features wire v002 gắn {text, segment_ids} ngay
trong từng item, không yêu cầu LLM tự đánh index hoặc đếm ký tự. Decision
dùng collection/index + segment_ids. Mỗi item tối đa ba ID, chỉ ghép các ID
liền nhau; các đoạn cách nhau giữ evidence riêng. materialize tính offset,
kiểm lại map/hash và gọi validator cuối. Schema cuối cùng không thay đổi:
features vẫn là mảng chuỗi, evidence vẫn là start/end, không lặp quote.

## Thử nghiệm thật

| Mẫu | Kết quả |
| --- | --- |
| Features wire v001 | 9 item nhưng thiếu evidence của một item; từ chối, giữ bản lỗi |
| Decision v001 | 7 item/7 evidence, 5 span phân biệt, dài nhất 105 ký tự |
| Features wire v002 | 9 item/9 evidence, 8 span phân biệt, dài nhất 429 ký tự sau ghép ID |

Hai kết quả cuối không có evidence trỏ toàn input. Features từ 13 mảnh,
decision từ 23 mảnh; mọi source span khớp TXT. Không có sửa tay output để
biến test thành pass. Đây chỉ là đạt kỹ thuật, verified=false và vẫn cần
review xem dẫn chứng có thật sự hỗ trợ ý nghĩa, đúng người và đúng luật.

Tổng năm POST trong lượt này: hai probe cap + hai pilot v001 + một lần test
features v002 sau sửa wire, usage provider báo 8.375 token. Không retry
payload tự động. Ledger hiện accounted 41.294, remaining 9.958.706, bao gồm
các khoản dự phòng từ request bị từ chối; không đồng nghĩa đã bị tính phí
41.294 token. Giữ nguyên tất cả khoản giữ trước đó.

## Đọc kết quả

Bắt đầu ở data/runs/kb-autonomous-v001/segmented-review-v002/review.md.
review-index.jsonl có 16 review_id, field JSON pointer, hash file đích và
span/dòng nguồn để sửa đúng chỗ. Response thật nằm tại:

- segmented-features-v002/features.response.json.
- segmented-pilot-v001/decision.response.json.

Các thư mục trên thuộc data/runs/kb-autonomous-v001/. segments.json là map
Python; wire.json là JSON trung gian do LLM trả, response.json là JSON chuẩn
cuối đã qua kiểm tra kỹ thuật. Giữ source TXT và output lịch sử nguyên trạng.
Không đưa các file này vào Git; trong commit chỉ có code/prompt/test và thống kê.

## Kiểm tra và điểm còn chặn

341 tests offline đạt: Unicode/CRLF, câu lặp, nguồn/map thay đổi, ID lạ,
dẫn chứng trùng/thiếu/quá nhiều ID, ghép đoạn liền nhau, literal pháp lý và
guard token. Lưu ý số hiệu 1 73 không được tự sửa thành173 khi trích literal.

Vấn đề dẫn chứng đã cải thiện và qua pilot; cap tổng vẫn chưa được provider
tôn trọng trong hai probe, xem xai247-output-cap-probes.md. Chưa đủ điều kiện
tự bật batch lớn, không resume scheduler hoặc xóa STOP khi chưa được duyệt lại.
