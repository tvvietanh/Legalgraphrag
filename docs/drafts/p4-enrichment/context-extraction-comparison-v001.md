# Thử nghiệm A+B so với A+B+phản biện C

## Phạm vi đã duyệt

Người dùng yêu cầu lưu archive và thử hai phương án trên5hồ sơ. Không tự
bật lịch cũ, không benchmark, chỉ commit local. Đợt này tối đa10 POST,
không retry tự động; dùng cùng ledger10M tại kb-autonomous-v001.
Quyền thử nghiệm này là tác vụ giới hạn mới, không tự gia hạn chạy đêm.

## Protocol

AB: prompt có tiêu chí liên quan/không lặp/tách ý; context có ID, paragraph,
thứ tự và liên kết hàng xóm. Output hai lớp actors/events và features bốn
nhóm, cùng unknowns và nguồn. C: thêm một request cùng model phản biện
output AB trên đúng nguồn AB. So sánh tác dụng tăng thêm của critic, không
phải ba hệ thống độc lập. Cùng model có thể giữ nguyên hoặc khuếch đại lỗi;
không coi self-critique là người kiểm định độc lập.

Input chỉ từ facts, không truyền decision. Rule lọc các đoạn có cue truy
tố/cáo trạng/đề nghị/quyết định/viện dẫn Điều; giữ đoạn bị loại và lý do ở
context-map để người đọc xem. Không đưa text bị loại vào payload. Chỉ nối
hàng xóm nếu liền nhau và cùng được phép. Bộ lọc là candidate, có thể loại
nhầm hoặc bỏ sót leakage; chưa chứng minh input sạch hoàn toàn.

Lấy mẫu cố định theo hash trong cohort48 trước, cân nhóm độ dài theo vòng
short/medium/long, bỏ hồ sơ đã thử. Loại mẫu quá ít ngữ cảnh sau lọc. Đây
không phải mẫu đại diện hoặc benchmark; frame48 cũng đã lọc kích thước.

## Năm hồ sơ

- cbba:925071 — shard-14:short
- cbba:1450317 — shard-13:medium
- cbba:1531206 — shard-06:long
- cbba:208145 — shard-01:short
- cbba:1287041 — shard-01:medium

## Đo và review

Đo được: schema/ID/span/literal, quan hệ ID có tồn tại, số actor/event/feature,
trùng text chuẩn hóa chính xác, độ dài dẫn chứng, token và latency. Không
dùng số feature tăng lên làm điểm coverage hoặc dùng cùng LLM tự chấm
để xác định phương án thắng. Chưa có gold nên độ đúng/đủ/liên quan cần đọc
nguồn theo rubric; chuẩn bị view X/Y ẩn tên phương án cho người dùng.

Mỗi output vẫn candidate/verified=false. Pending giữ subject_id, field,
source và dòng/span. Giữ response lỗi thay vì sửa tay thành pass.

## Code và đầu ra

context_experiment.py tạo context/schema, kiểm liên kết và tính metric;
compare-context-extraction.py chọn mẫu, chạy tuần tự AB rồi C, ghi usage,
QC và output. Prompt nằm trong features-context-ab.md và
features-context-critic-c.md. Dữ liệu chỉ ở data/runs/context-comparison-v001/
workspace gốc: selection, summary và từng cbba-ID/{ab,c}.input/response.json.

## Trạng thái

Đã hoàn tất5hồ sơ/10POST, không retry request lỗi. 357 unit tests offline
đạt. Năm hash nguồn và việc hai nhánh dùng cùng segments đã được đối chiếu;
ledger có đúng10role request duy nhất. Mọi output vẫn candidate.

| Phần | Đạt kỹ thuật | Token provider báo |
| --- | --- | --- |
| AB | 2/5 | 35.034 |
| Bước C bổ sung | 3/5 sau phản biện | 48.358 thêm |
| Quy trình AB+C đầy đủ | 3/5 | 83.392 tổng |

AB+C tốn khoảng2,38lần token của AB trong mẫu này. Thời gian provider đo
AB462,295giây; C thêm463,430giây, chưa tính chuẩn bị/report. Không gọi số
token thành giá tiền vì chưa có đơn giá thực tế. Ledger toàn đợt sau test
accounted164.772, còn9.835.228/10M, gồm các khoản giữ chưa rõ kết quả.

Chi tiết:925071 AB lỗi literal do LLM nối lại chữ trong nguồn OCR; C JSON
không đọc được.1450317 cả hai đạt.1531206 AB vượt baID hỗ trợ ở một feature;
C sửa lỗi schema nhưng còn literal không khớp.208145 cả hai đạt.1287041 AB
vượt sốID và thiếu trường, C qua QC. Tỷ lệ này là tuân thủ hợp đồng kỹ thuật,
không phải accuracy pháp lý hoặc bằng chứng coverage. Không so tổng lỗi
literal giữa hai nhánh khi một nhánh bị chặn ở schema trước đó.

Lần dừng đầu do C trả JSON sai định dạng đã được phân biệt với lỗi HTTP: có
usage/metadata nhưng content không parse được. Giữ request đó là failed,
không gửi lại; tiếp tục4hồ sơ khác trong8request còn lại. Không đổi prompt,
schema hay đầu vào giữa chừng. Raw content sai đầu tiên không được client
cũ lưu; các lần sau client giữ content local để review, không đưa lên Git.

## Nhận xét đọc nguồn sơ bộ

C có sửa trường hợp biến “không thấy xảy ra” thành khẳng định “không xảy
ra”, và làm rõ một liên kết chủ thể. Nhưng còn cách diễn đạt về hai tên
có thể mạnh hơn mức chắc chắn của nguồn. Cũng có trường time_as_written
chép cả câu sự kiện ở cả hai nhánh: khớp chữ không đồng nghĩa đúng ý nghĩa
của trường. Những nhận xét này chưa phải đánh giá chuyên gia hoặc gold.

## Kết luận tạm thời và thứ tự review

A+B tạo được lớp actor/event và feature thay vì chỉ tóm tắt. C có ích cho
một số lỗi nhưng không phải phép kiểm độc lập hoặc đảm bảo luôn cải thiện.
Chưa chốt phương án thắng về ngữ nghĩa. Không nên mở C đại trà chỉ dựa trên
3/5 so với2/5; ưu tiên review5mẫu và xử lý source/literal/schema trước. Có
thể cân nhắc C cho các trường hợp bị gắn cờ sau khi kiểm lợi ích thực tế.

Bắt đầu ở data/runs/context-comparison-v001/review.md (workspace gốc).
Mỗi hồ sơ có blind-review.md với cùng nguồn và hai nhãn X/Y, chưa hiện
phương án; human-review.csv có rubric1–5 để người dùng điền. Đọc mapping,
metrics và preliminary-observations sau khi tự review nếu muốn giảm định
kiến. Đây không phải double-blind. pending-review.jsonl có19mục QC với
field và vị trí nguồn; nhận xét thủ công sơ bộ có4mục riêng.

## Giới hạn

Mẫu5nhỏ, được chọn từcohort48 đã lọc byte/nguồn và tiếp tục lọc cue, không
đại diện corpus. Rule có thể bỏ sót leakage hoặc loại nhầm ý quan trọng.
Schema caps actor12/event16/feature8 mỗi nhóm có thể ràng buộc hồ sơ dài;
số đạt không thay thế kiểm độ đầy đủ. Critic cùng model có nguy cơ giữ hoặc
khuếch đại lỗi. Hai bản output mới chỉ là sidecar thử nghiệm, chưa thay
schemaCase, chưa tích hợp vào KB production hoặc benchmark. Lịch cũ vẫn dừng.
