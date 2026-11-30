# Nhiệm vụ KB-building

1. Đọc snapshot-manifest: 5.000 response là đầu vào phát triển, không phải KB
   production. Dùng output/source-map/validation, giữ response lỗi để xử lý sau.
2. Tạo công cụ mapping vụ việc và near-duplicate, có review queue và evidence;
   tách corpus/dev/test theo vụ việc nếu đánh giá LJP trên bản án.
3. Stage bằng `scripts/labor-b-kb.py`; code thật ở `src/vnlegal/rag/extractions.py`.
   Raw source được kiểm lại; graph actor/event/feature luôn là candidate.
4. Chuẩn hóa law provenance/phiên bản, dùng `build_fact_graph.py`,
   `build_rule_graph.py`, `build-task7-rule-graph.py`, `build_ontology_graph.py`
   theo đúng schema/đầu vào được tài liệu hóa. Không suy điều luật kết tội từ
   các feature text của extraction.
5. Chuẩn bị corpus chung case+law cho cả sáu pipeline. Chỉ mục vector và graph
   có thể khác cấu trúc nhưng phải khai báo cùng bộ source IDs và split.
6. Pin embedding provider/digest, cache theo hash nguồn/model; dựng snapshot
   mới, chạy validate và bind-project-graph. Không đổi flags để vượt gate.

Đầu ra: documents/chunks + manifest, graph snapshots + provenance/readiness,
feature records, mapping nguồn và split, vector index, báo cáo coverage/chất
lượng/lỗi. Đường dẫn mặc định `data/kb/labor-b-*`; code/data của laborA độc lập.

Snapshot đã có luật/benchmark để chạy smoke retrieval; muốn dùng nguyên layout
Task7/law sources chính thức ngoài subset thì xem `docs/drafts/p1-data/hugging-face-restore.md`
và tải đúng nhóm từ HF. Không nhầm metadata manifest của release đầy đủ với
một snapshot chỉ có subset case. Không đưa full verdict vào facts query của LJP.
