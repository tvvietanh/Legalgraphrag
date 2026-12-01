# Công việc tiếp theo: từ KB ứng viên đến benchmark sáu phương án

## Protocol đã thống nhất

Dùng ViLegalExperts hình sự, bộ200test và40dev cố định. Chưa coi nhãn upstream là gold pháp lý đã duyệt. Sáu phương án chính:

| CLI variant | Nội dung |
|---|---|
| vector | Naive Vector RAG; baseline cuối dùng dense embedding cố định |
| naive-graph | Naive Graph RAG trên cùng corpus; graph đồng xuất hiện/truy xuất, không đồng nghĩa graph ba tầng đã xác thực |
| graph-agent1 | Graph dự án + Agent1 (Researcher) |
| graph-agent2 | Graph dự án + Agent2 (Auditor) |
| graph-agent3 | Graph dự án + Agent3 (Adjudicator) |
| legalgraphrag | Graph dự án + cả ba agents |

Adapter Agent3 hiện vẫn có gate Auditor deterministic để không tạo evidence đã duyệt giả; khi báo cáo ablation phải ghi rõ gate này và số model calls thực tế. Chưa được khẳng định Agent3 đã tối ưu cho QA.

`project-graph` là ablation thêm nếu cần, không tự đưa thành mô hình thứ bảy trong báo cáo chính. Mã `config/rag-experiments.json` cũ còn đường dẫn corpus trước và tùy chọn thứ bảy; **không dùng làm cấu hình active**. File `config/kb-handoff-experiments.json` là kế hoạch mới, chưa phải kết quả và chưa bật generation.

Cùng snapshot nguồn, cùng câu hỏi/split, cùng model/revision sinh đáp án và embedding khi phù hợp, cùng giới hạn context/topk và budget tổng. Mỗi agent có chức năng khác nhau nhưng phải ghi số model calls/tokens/latency để so công bằng; không tuyên bố compute bằng nhau nếu một pipeline gọi ba agents. Đo retrieval và answer quality tách biệt. TF-IDF hiện chỉ là pilot lexical, chưa thay cho Naive dense Vector RAG. Naive graph dùng TF-IDF để lấy seed ở pilot này; định nghĩa baseline phải được đóng băng trước200test.

## Bảy giai đoạn còn phải chốt

1. **Đóng băng và kiểm toán dữ liệu.** Đã có snapshot5.401 +1.050, SHA và revalidation. Giữ nguyên raw/response/error. Trên máy khác restore pinned HF, xác minh hashes rồi chạy test thực tế. Tập1.050 mới chưa được mapping/metadata policy như5.401; không coi toàn bộ6.451 sẵn sàng build verified KB.
2. **Rà soát định danh, số/ngày, nhóm vụ việc và split.** Dùng evidence offset từ nguồn, đánh giá32 liên kết ứng viên; kiểm tra664 thiếu metadata,4.083 flag và1.050 mới. Giữ pending nếu chưa chắc. Hai ID cbba:334160, cbba:70512 vẫn bị loại khỏi KB. Không ghép chủ thể giữa tài liệu chỉ do tên trùng; nhóm leakage hiện chỉ là bảo vệ tạm. Không tuyên bố matter-disjoint hoàn tất.
3. **Hoàn thiện corpus chuẩn dùng chung.** Hiện652case+844law; expand bằng selection mới sau rà soát. Không thay thế nguồn bằng text do LLM viết lại. Chunks giữ offset, hash, source_id; source ID luật cần khớp qrels. Đã sửa756 heading-only luật; giữ test hồi quy, không quay vềv001.
4. **Hoàn thiện ba tầng KB và review luật.** Fact/Rule/Ontology hiện candidate. Review bằng chứng, actor/event/features, hiệu lực phiên bản luật tại thời điểm vụ việc và checklist điều kiện; không tự đặt verified=true. Rà soát yêu cầu human review có trong `audit/`, preparation và mapping policy. Ontology lexical hiện có không phải semantic model; nếu đổiBGE phải làm phiên bản mới và đo lại. Chỉ đánh dấu reviewed bằng receipt người duyệt, không sửa cờ để vượt gate.
5. **Dựng index, nối graph và agents.** Resume BGE từ cache đã kiểm tra; hoàn tất dev40 dense trước. Tạo source-map/corpus-bound graph từ các phần được duyệt. Các agent scripts đã có, nhưng cần kiểm tra hợp đồng input/output: Agent3/Adjudicator trước thiên về dự đoán bản án, phải thiết kế adapter QA có trích dẫn và abstention theo evidence. Kiểm tra unit/integration trên dữ liệu thật cho từng agent. Mọi graph variant đang bị chặn là chưa sẵn sàng, không phải chất lượng0.
6. **Thử nghiệm dev có kiểm soát.** Rà soát nhãn/gold và rò rỉ, cố định protocol. Chạy retrieval Recall@1/3/5,MRR,nDCG; thêm answer metrics phù hợp và đánh giá người về đúng luật/citation/hallucination/abstention; đo latency,p50/p95,tokens,calls,lỗi trên cùng máy. Điều chỉnh chỉ trên40dev. Generation cần chủ dự án duyệt model/key/budget mới; không lấy budget extraction để tự gọi. Các agent chức năng khác nhau cần ablation để tách tác dụng retrieval,reasoning,verification.
7. **Chạy200test và báo cáo.** Chỉ sau khi corpus/model/protocol được pin và review đủ điều kiện; chạy đúng sáu variants, lưu manifest/hash/raw/prompt/output/citations/usage/error. Báo cáo paired differences và confidence intervals phù hợp; không suy diễn ý nghĩa thống kê từ40dev nhỏ hoặc mixed qrel levels. Có thể thực hiện thêm project-graph ablation riêng, giữ tên/scope rõ. Không chạy test để chọn cấu hình rồi công bố cùng tập là held-out.

## Mã cần đọc và nối tiếp

- `src/vnlegal/pass_snapshot.py`, `kb_final_check.py`, `kb_preparation.py`: đóng băng, kiểm tra, mapping và forms; code validator được pin trong snapshot.
- `common_corpus.py`, `law_context.py`, `candidate_kb.py`: corpus ưu tiên, luật đầy đủ, ba tầng/index ứng viên.
- `onnx_embedding.py`, `scripts/run-semantic-dev.py`: tải public explicit, local embedding, cache, resume, dense dev40.
- `src/vnlegal/rag/`: benchmark,corpus,index,metrics,experiment,CLI; `scripts/rag-benchmark.py` là entrypoint.
- `src/vnlegal/agents/`: implementation các agents và model adapters; đọc source trước khi khẳng định QA pipeline đã hoàn chỉnh.
- `docs/drafts/p5-graph/graph-readiness-v001.md`, `fact-review-first10-v001.md`: review lịch sử, có đường dẫn dataset cũ; không coi là review đã duyệt toàn KB mới.

Không đổi active pointer cũ hoặc sửa frozen artifacts. Code mới ở `src/vnlegal`, entrypoints `scripts`, cấu hình không mật `config`, unit tests `tests`, hướng dẫn `docs/offices`, thực nghiệm/artifact trong `data` theo [conventions](../../conventions.md). Version tên rõ và output mới. File checklist để trống là pending, không phải pass. Khi thiếu quyết định của người duyệt, vẫn hoàn thiện các phần độc lập có thể kiểm chứng trước rồi báo phần cần duyệt.
