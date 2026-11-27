# Review pilot Fact Graph: đầu vào và hạn mức

## Kết quả Git và kiểm tra kỹ thuật

Remote office-khang đã được đối chiếu và khớp commit a08e9eb do người dùng
push. Chưa merge main. Sau đó bổ sung audit-fact-pilot.py để kiểm đầu vào KB.
Đã kiểm 10 file theo manifest pin từ release HF, 4 tham chiếu field khớp
nguyên văn, hash TXT gốc và bản copy trùng, hai input nằm trong đúng field
và không chồng lấn. Schema hợp lệ. 309 tests offline đạt, không gọi mô hình.

Kết quả local: data/runs/task-09-02-input-audit-v001/validation.json.
Kế hoạch request local: cùng thư mục, request-plan.json. Đây là kết quả kỹ
thuật, không phải xác nhận nội dung hoặc chứng minh đã loại mọi leakage.

## Đọc ở đâu

Mẫu nằm trên [Hugging Face tại commit cố định](https://huggingface.co/datasets/legalgraphrag-teamm/vn-legalgraphrag-data/tree/b45aeda06cbba853271106b319e5e516bf252028/draft/experiments/fact-pilot-v001).
Repo private nên người đọc cần quyền truy cập. Không copy dữ liệu mẫu vào GitHub.

- features.input.json: case_id (mã hồ sơ), passage_id (tên đoạn),
  source_start/source_end (offset Unicode trong TXT gốc), text (đoạn tình tiết).
- decision.input.json: cùng hợp đồng, nhưng chỉ đoạn quyết định để lấy nhãn.
- prompt-features.md và prompt-decision.md: chỉ dẫn riêng cho hai request.
- Hai file output.schema.json: hợp đồng đầu ra, không sửa JSON case gốc.
- case-source.txt, source-record.json và manifest.json: đối chiếu đoạn nguồn.

Đặc trưng gồm thông tin bị cáo, hành vi, người bị hại/tài sản, ý định/hối cải
nếu đoạn nguồn có căn cứ; evidence chỉ offset hỗ trợ từng item. Quyết định
gồm bị cáo, tội danh, viện dẫn nguyên văn và evidence. Warning ghi phần mơ hồ;
không suy hiệu lực luật, không nhập người cùng tên và không gán verified.

## Người dùng cần duyệt nội dung

1. features.input.json: cắt trước phần cáo trạng/đề nghị hình phạt có hợp lý
   không? Từ mô tả hành vi vẫn có thể gợi tội danh; chưa coi mẫu là benchmark.
2. Đối chiếu người cha/người bị cáo trong case-source.txt, không merge theo tên.
3. decision.input.json: giữ viện dẫn bị tách chữ/số và các phiên bản BLHS
   nguyên văn; chưa tự quy về bản hợp nhất mới nhất.
4. Hai prompt/schema: các trường và nguyên tắc mảng rỗng + warning khi thiếu
   căn cứ có phù hợp không? Output luôn là candidate để người dùng review.

## Đề xuất chạy sau khi được duyệt

Hai request độc lập với gpt-6.1-sol: một features, một decision; không truyền
đầu ra decision vào features. Mỗi request tối đa 16.000 byte payload đầu vào
và 2.048 token đầu ra, tổng tối đa 4.096 token đầu ra, không retry tự động.
Số token đầu vào và tiền thực tế chưa đo; giới hạn byte không phải giới hạn
token hoặc cam kết tổng chi phí. Chỉ gửi đoạn chọn, không gửi toàn bộ bản án.
Lưu output/usage trong data/, kiểm schema/span/ID, rồi trình review; không
tự mở rộng corpus, build graph production hoặc cập nhật nhãn đã xác minh.

Chưa có quyền thực hiện hai request này. Tiếp tục goal chỉ cho phép chuẩn bị
kỹ thuật, không tự ghi accepted cho mẫu hoặc cấp ngân sách.

## Vị trí đối chiếu đã tính từ TXT gốc

- features: offset [1838, 3781), dòng 61–65 của case-source.txt.
- decision: offset [8952, 10016), dòng 111–141 của case-source.txt.
