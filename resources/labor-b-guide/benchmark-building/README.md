# Nhiệm vụ benchmark-building

Sáu pipeline chính có trong config/labor-b-experiments.json và wrapper run.sh.
Giữ chung generator, snapshot nguồn, câu hỏi, seed, giới hạn context và protocol.
Báo cả số lần gọi/tổng token vì số bước model của các pipeline khác nhau.

Bộ QA: ViLegalExperts commit cố định trong manifest, 200 local test + 40 dev,
137 câu test có article qrel, 63 chỉ document qrel. Không tune trên test. Đây
là pilot hình sự/corpus local, không phải điểm official full-corpus benchmark.

Việc cần thực hiện:

1. Chạy plan và retrieval offline, đọc blocked/readiness; tách kết quả lexical
   TF-IDF khỏi dense embedding. Source code dense hỗ trợ Ollama model đã có,
   bắt buộc digest. Không có trọng số BGE/LLM được đóng gói hay tự huấn luyện.
2. Ghép corpus chung 5.000 case + luật sau bước KB, loại nguồn không đủ điều
   kiện bằng tiêu chí chung; đóng băng snapshot cho tất cả mô hình.
3. Kiểm adapter QA của ba Agents. Các Agent gốc hướng về tình tiết/LJP:
   Auditor cần thời điểm sự kiện khi xét hiệu lực; Adjudicator cần audit hợp lệ.
   QA nguồn không có event_date nên không được tự gán ngày để có điểm.
   Agent3-only hiện dùng audit gate không LLM, có thể abstain vì thiếu kiểm
   điều kiện ngữ nghĩa. Cần thiết kế/kiểm thử ablation hợp lý, báo giới hạn rõ;
   không chế tạo một audit đã pass hoặc thay cờ production_ready để chạy.
4. Nếu viết QA adapter mới, tách kiểm chứng câu trả lời trên văn bản luật khỏi
   kết luận áp dụng luật cho một vụ án; giữ luồng LJP cũ và kiểm thử chống hồi quy.
   QA adapter phải được đánh giá riêng trước khi gọi kết quả là hệ thống đầy đủ.
5. Chạy generation có sublimit, lưu raw/model usage/trace; không POST lại lỗi
   không chắc chắn. Chỉnh trên dev, khóa cấu hình rồi dùng test một lượt báo cáo.
6. Đo Recall@k/MRR/nDCG theo mức nhãn, EM/token F1 như proxy; review ngữ nghĩa,
   trích dẫn đúng và unsupported claims bằng tập đã gán nhãn bổ sung. Báo
   mean/median/std/p95 latency, token và lỗi, cùng số câu thực được chấm.

Không dùng label/gold_source_ids trong prompt truy xuất hoặc trả lời. Không
gộp blocked/error thành điểm tốt hoặc tự điền đáp án chuẩn cho lượt thất bại.
Output dưới data/runs/labor-b-*; report nêu rõ corpus nào thực sự được dùng.
