# Prompt triển khai benchmark và experiments

Hãy đọc config/labor-b-experiments.json, resources/labor-b-guide/benchmark-building/README.md,
src/vnlegal/rag/, src/vnlegal/agents/ và tests/test_rag_benchmark.py.
Chuẩn bị đúng sáu pipeline chính, giữ chung LLM/snapshot/questions/context.
project-graph không Agent chỉ là đối chứng phụ nếu cần; ghi tách khỏi sáu mô hình chính.

Bộ ViLegalExperts đã pin có 200 test/40 dev, article/document qrels riêng.
Không đưa gold answer/qrels vào query prompt, index hoặc metadata truy xuất.
Không tune test; dùng dev để chọn chunk/top-k/prompt. Pin model/revision và
lưu số calls, token, raw responses, trace, thời gian từng bước.

Giải quyết rõ mismatch QA với Agent gốc hướng LJP: event_date thiếu thì không
giả lập; Agent3-only không được dùng một audit pass chế tạo. Nếu viết QA adapter,
tách nhiệm vụ QA trên nguồn luật khỏi việc kết luận áp dụng cho vụ án, giữ
kiểm tra bằng chứng và tests LJP cũ. Không sửa verified flags để có điểm.

Chạy offline smoke trước. Khi input đủ điều kiện và có phạm vi generation do
người vận hành giao, chạy pilot có sublimit 2M trong ledger 30M laborB. Không
chạy thêm generation cùng extraction nếu vượt mức đồng thời đã giao.
Checkpoint theo question/config/model/snapshot; không tự retry POST uncertain.

Report: coverage/status/error trước điểm số; Recall/MRR/nDCG theo nhãn,
EM/token-F1 như lexical proxy; latency mean/median/std/p95, token/calls, semantic
review còn thiếu. Không gọi TF-IDF là BGE và không công bố pilot local như
official full-corpus ViLegalExperts score. Bàn giao code/tests, config đã khóa,
manifest/hash và kết quả thực chạy, không tạo kết quả LLM giả.
