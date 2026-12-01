# Review Fact — 10 hồ sơ đầu tiên

Ngày 01/12/2026. Người dùng đã duyệt chuẩn bị bộ review; chưa duyệt nội dung
trích xuất. Đầu ra hiện hành ở workspace gốc:
`data/review/fact-review-first10-v001/README.md`, tiếp theo mở `index.html`.

## Mẫu và cách đọc

Chọn có chủ đích sáu hồ sơ technical_pass không có cờ và bốn hồ sơ
technical_pass có cờ từ inventory của [P5-09](graph-readiness-v001.md).
Không coi đây là mẫu ngẫu nhiên để tính độ chính xác toàn tập.

Sáu tình huống không có cờ: một chủ thể được trích, nhiều chủ thể, đủ bốn
nhóm đặc trưng, trống defendant_info, trống criminal_acts và nhiều sự kiện.
Đây là đặc tính output, không tự xác nhận số bị cáo hay loại vụ án.
Bốn hồ sơ có cờ được chọn để kiểm danh tính, con số, bỏ sót và rò rỉ nhãn.
Nhóm này cũng bao phủ legal_role_unconfirmed. Mỗi hồ sơ ghi lý do chọn.

Trang HTML có 178 mục review: actor, event, feature và năm câu hỏi toàn
hồ sơ. Giữ actor_ids/event_ids trong từng mục để kiểm các quan hệ graph;
đặt dẫn chứng nguyên văn, segment ID và offset cạnh kết quả. Toàn đoạn
trước lọc, các segment thực cấp cho model và toàn văn TXT được phân biệt.
Không dùng nội dung ngoài input để nói model đã có bằng chứng cho output.

Chọn Đúng / Cần sửa / Chưa đủ căn cứ; ghi lý do, sửa đề xuất và segment ID.
Mọi lựa chọn ban đầu là Chưa review, không điền sẵn kết luận của người dùng.
Kiểm theo thứ tự: chủ thể → sự kiện → features → độ đầy đủ → loại thông tin
và rò rỉ → kết luận hồ sơ. Tên trùng không đủ để gộp người; lời khai không
tự thành nhận định đã được tòa xác nhận; thiếu dữ kiện không thành phủ định.

Nút xuất JSON lưu kết quả hoặc tiến độ. Trang không tự lưu sau khi đóng và
chưa nhập lại JSON; muốn ghi nhiều lượt, chỉnh `review.md` hoặc bản copy
`review-template.json` bằng editor. Bộ review chạy offline, không tài nguyên
ngoài trang hoặc API. Chưa có chức năng import kết quả để sửa corpus/graph.

## Source và chạy lại

`scripts/prepare-fact-review.py` đọc inventory audit, output JSON, source-map
và TXT; gọi `extraction_batch.quality()` để đối chiếu trạng thái/flags và
kiểm SHA256/đoạn nguồn. Chọn mẫu ổn định, tạo HTML, Markdown, template JSON,
selection và manifest. Không sửa response, nhãn hay trạng thái verified.

Từ workspace gốc:

```bash
.venv/bin/python .worktrees/office-khang/scripts/prepare-fact-review.py \
  --workspace "$PWD"
```

Mặc định tạo `data/review/fact-review-first10-v001/`; từ chối ghi đè thư mục
đã có. Để làm bộ khác dùng `--output` thư mục mới; không xóa review đang có.
Manifest pin hash nguồn/response/source-map, inventory và script. Đây là
script làm review, không được pipeline agents gọi tự động.

## Kiểm tra thực chạy và giới hạn

- 10 case ID khác nhau, đúng tỷ lệ 6/4; 178 item ID khác nhau.
- Toàn bộ lựa chọn pending, note trống; verified=false.
- SHA256 đầu vào và file đầu ra khớp manifest; passage/segments đối chiếu
  nguồn và validator chạy lại. 374 hồ sơ sạch được đọc để chọn sáu mẫu.
- HTML có đủ 178 select và 178 textarea khớp template; không external asset.
- JavaScript qua `node --check`; chưa kiểm thao tác hiển thị/xuất file bằng
  trình duyệt thật. QA ghi tại `data/runs/fact-review-first10-qa-v001.json`.

Chưa thực hiện review ngữ nghĩa thay người dùng; chưa đánh giá luật/hiệu lực
hoặc checklist. Sau phản hồi mới tổng hợp lỗi, chốt tiêu chí và quyết định
cách mở rộng, không tự suy “duyệt mẫu” thành “verified toàn corpus”.
