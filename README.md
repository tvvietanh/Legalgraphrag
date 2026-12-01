# Vietnamese LegalGraphRAG

## Bàn giao KB hiện hành — 01/12/2026

Đọc [BANGIAO.md](BANGIAO.md) để lấy release HF private được pin:6.451 pass,
KB ứng viên652hồ sơ+844điều luật, benchmark200test+40dev và cache BGE đang dở.
Extraction và BGE đã dừng; không khởi động bằng hướng dẫn phân công cũ.
Lệnh restore, kiểm chứng và prompt cho Codex tiếp quản nằm trong file bàn giao.

## Bàn giao laborB lịch sử — 30/11/2026

Nhánh nguồn: **office-khang**. Hướng dẫn cài đặt, lấy snapshot HF 5.000 response,
chạy worker riêng và chuẩn bị sáu pipeline RAG ở
[resources/labor-b-guide/README.md](resources/labor-b-guide/README.md).
[guide-for-laborB.zip](guide-for-laborB.zip) chứa source đầy đủ và tài liệu/prompt
bàn giao; key thật và dữ liệu private được lấy riêng, không ở GitHub/zip.
Đọc [conventions.md](conventions.md) và [quy ước laborB](resources/labor-b-guide/conventions.md).

Các thông số15request/30M dưới đây là phân công lịch sử, không phải lệnh khởi chạy hiện hành.

Snapshot 5.000 là đầu vào phát triển có lỗi/chưa review, không phải KB production.
Extraction laborA/laborB có tập mã hồ sơ và ledger riêng; không chạy cùng một
phân công trên hai máy. Ngân sách mới 30M/máy, 15 request/wave, nghỉ 2 giây sau wave.

## 1. Giới thiệu

Tái lập hướng LegalGraphRAG cho pháp luật hình sự Việt Nam, ban đầu tập trung
nhóm tội xâm phạm sở hữu. Hệ thống hỗ trợ nghiên cứu, không thay quyết định pháp lý.
Tham khảo [LegalGraphRAG](https://github.com/XMUDeepLIT/LegalGraphRAG);
thiết kế lịch sử ở docs/drafts/; phạm vi đã thống nhất ở
[overall.md](docs/offices/overall.md).

GitHub chỉ lưu code và tài liệu; dữ liệu ở
[Hugging Face](https://huggingface.co/datasets/legalgraphrag-teamm/vn-legalgraphrag-data).
`official/` là TXT dự án đã chốt; `draft/` là JSON/graph thử nghiệm.

## 2. Hướng dẫn cài đặt

Cần Python >= 3.10. Từ root checkout, tạo virtualenv và cài `pip install -e .`.
Để dùng công cụ HF, cài thêm `pip install -e ".[data]"`.
Hướng dẫn chạy hệ thống local đầy đủ sẽ bổ sung sau.
Không tự tải mô hình, gọi API trả phí hoặc tải dữ liệu khi mở repo.

## 3. Thiết kế cơ bản

- Fact Graph: tình tiết và đặc trưng vụ án gắn nguồn.
- Ontology Graph: khái niệm, đặc trưng và checklist pháp lý.
- Rule Graph: văn bản luật, Điều/Khoản/Điểm và quan hệ đã được review.
- LLM xây KB hỗ trợ trích ý nghĩa; LLM suy luận tổng hợp bằng chứng.
- User cung cấp tình tiết; Researcher tìm bằng chứng; Auditor kiểm điều kiện;
  Adjudicator tổng hợp kết quả. Không bắt buộc mỗi vai trò dùng mô hình riêng.

Luồng: nguồn → TXT chuẩn hóa → JSON → enrichment/review → graph → agent.
Code hiện hữu chưa chứng minh KB ba tầng đã hoàn chỉnh.

Kiểm tra local ngày 01/12/2026: [response, graph thử và agents](docs/drafts/p5-graph/graph-readiness-v001.md).
Đã kiểm lại 5.137 JSON response, dựng Fact sandbox 374 hồ sơ; chưa phải KB production.

Bộ [review Fact 10 hồ sơ đầu tiên](docs/drafts/p5-graph/fact-review-first10-v001.md)
đã chuẩn bị offline, kèm dẫn chứng và biểu mẫu; đang chờ review nội dung.

## 4. Cấu trúc source code

- `docs/offices/`: thiết kế đã thống nhất, tiếng Anh.
- `docs/drafts/`: quá trình phát triển, tiếng Việt; `others/` lưu thảo luận chung.
- `scripts/`: lệnh build/chạy; `download-dataset.py` lấy dữ liệu HF theo commit cố định.
- `config/`, `prompts/`: cấu hình mẫu và prompt, không chứa khóa.
- `src/vnlegal/`: thư viện Python xử lý văn bản và hợp đồng dữ liệu.
- `schemas/`: schema kiểm tra dữ liệu, không chứa dữ liệu thật.
- `tests/`: kiểm thử offline bằng fixture tổng hợp.
- `conventions.md`: quy ước tên, dữ liệu, review và Git.

Bản đồ file và thứ tự gọi hàm: [source-code-map.md](docs/offices/source-code-map.md).
Code được đưa sang từng commit; xem tiến độ ở
[refactor-commit-plan.md](docs/drafts/others/refactor-commit-plan.md).

## Chạy tiếp công việc KB

Bộ chạy, checkpoint, ngân sách và cách dừng/dọn:
[hướng dẫn tự động](docs/drafts/others/chat-autonomous-kb-run.md).
Không tự gọi model hoặc lập lịch khi chỉ mở repo.

## Skill hỗ trợ làm việc

[discussion-archive](skills/discussion-archive/SKILL.md): nhắc lưu các phiên
thảo luận quan trọng; đầu vào là thảo luận/quyết định và bằng chứng thí nghiệm,
đầu ra là bản tóm tắt tiếng Việt trong docs/drafts/others/, không chứa dữ liệu thật.
