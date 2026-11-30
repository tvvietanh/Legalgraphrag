# Prompt triển khai KB

Hãy đọc resources/labor-b-guide/kb-building/README.md và src/vnlegal/rag/extractions.py,
fact_graph.py, rule_graph.py, compact_rule_graph.py, ontology_graph.py.
Kiểm snapshot 5.000 response qua config/labor-b-data.json, ghi rõ scope nguồn.

Xây công cụ chuẩn hóa, mapping matter_group_id và phát hiện trùng vụ việc có
bằng chứng/queue review. Giữ source_id, raw hash, evidence span, law version.
Chỉ stage extraction đạt kỹ thuật và kiểm lại nguồn; response lỗi giữ riêng.
Không coi technical_pass là legal verified hoặc tự suy tội danh/điều luật gold.

Tạo corpus chung case+law, graph ứng viên và vector index có manifest/hash.
Dùng data/kb/labor-b-<topic>-v001/ cho output, không sửa snapshot input.
Nếu cần LLM để chuẩn hóa, làm plan request/token và tôn trọng ledger 30M của
laborB; không tự vượt sublimit/đặt lại ledger. Chưa có embedding service thì
chuẩn bị adapter/config, không cài model hoặc system service tự động.

Kiểm thử: held-out/cùng vụ việc không vào corpus/summary; span trỏ đúng nguyên
văn; duplicate ID bị chặn; build lại không ghi đè output; không tạo verified
thông qua một thao tác chuyển định dạng. Bàn giao manifest, source map,
readiness và báo cáo phần đã/chưa đủ điều kiện cho Agents.
