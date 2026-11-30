# Prompt mở đầu cho coding agent trên máy laborB

Bạn đang làm dự án LegalGraphRAG pháp luật hình sự Việt Nam tại
https://github.com/tvvietanh/Legalgraphrag, nhánh nguồn office-khang.
Hãy đọc AGENTS.md, conventions.md, README.md và resources/labor-b-guide/README.md.
Nếu đang dùng guide-for-laborB.zip, đọc manifest zip và dùng source office-khang/
trong đó làm một workspace duy nhất; đừng chạy thêm bản clone cho cùng phân công.

Nhiệm vụ được giao: chuẩn bị KB từ snapshot HF 5.000 response đã thu được,
chuẩn hóa benchmark ViLegalExperts hình sự 200 test/40 dev và sáu pipeline:
Naive Vector RAG, Naive Graph RAG, Graph+Researcher, Graph+Auditor,
Graph+Adjudicator, Graph+cả ba Agents. Dùng chung LLM để so sánh các pipeline.

Trước tiên kiểm tra cấu trúc code, manifest HF và trạng thái input. Tạo báo cáo
readiness rồi triển khai các phần độc lập, kiểm thử bằng fixture tổng hợp.
Sử dụng code hiện có, giữ thư viện trong src/vnlegal/ và CLI trong scripts/.
Nhánh làm việc gợi ý labor-b/kb-benchmark-v001 từ office-khang.

Worker extraction laborB có tập hồ sơ riêng, 30M token, 15 request/wave và
nghỉ 2 giây sau cả wave. Không chạy laborA hay gửi lại 5.000 hồ sơ snapshot.
Mọi generation benchmark tính vào cùng 30M của laborB, sublimit 2M.
Không tự gọi paid API chỉ vì mở repo; đọc phạm vi người vận hành đã giao
cho phiên hiện tại. Không đọc/in key hoặc đưa key vào prompt/code/Git.

Đọc tiếp prompts/01-kb-builder.md và 02-benchmark-builder.md. Báo code đã làm,
test thực chạy, dữ liệu còn thiếu và giới hạn; không ghi claim hoàn thành giả.
