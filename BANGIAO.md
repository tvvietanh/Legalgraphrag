# Bàn giao LegalGraphRAG — 01/12/2026

## Cập nhật 03/12/2026: đã kết thúc phiên benchmark GPU thuê

- Ubuntu/RTX PRO 4000 Blackwell đã được cấu hình; 323 tệp đầu vào khớp SHA-256.
  Giữ nguyên corpus, BGE-M3 INT8 index và graph candidate; không extraction,
  không nâng verified/production, không API trả phí và không inference local.
- Qwen3:4B cho cả ba hệ thống, Agent và Judge. Phương án đề xuất là Full QA adapter
  (Researcher → Auditor → Adjudicator QA), không phải pipeline LJP đã duyệt pháp lý.
- Dev40 lấy từ Train: đủ 120/120 kết quả không lỗi. Bộ chính300 = Test205 + Train95:
  đủ 900/900 bản ghi, không lỗi generation, nhưng một lượt Judge Vector bị lỗi schema.
  Query `vle:qa:test:4599`: raw có reference_ids lặp ID11; giữ nguyên để chấm bổ sung sau.
- Test205 có 204 câu đã được đo retrieval/baseline; không gọi là blind holdout mới.
  Báo cáo tách cohort và mẫu số; không tự điền điểm cho lượt Judge lỗi.
- Người dùng đã yêu cầu **không chạy thêm 100 câu mở rộng**. Extension có 0 kết quả;
  không tự khởi chạy lại benchmark hoặc model. Extraction tiếp tục giữ dừng.
- Run gốc và checkpoint: `data/runs/labor-a-gpu-300-v003/`.
  Các lần smoke/thử thất bại và raw được giữ riêng, không ghi đè.
- Archive cuối: `data/backups/rental-gpu-20261203-final-20261203T045631Z/`.
  Đã xác minh toàn bộ 14.146 tệp (138.266.966 byte) bằng SHA-256.
  Hoàn tất kiểm tra lúc 11:57:27, sau mốc thuê dự kiến 11:51:20 khi SSH vẫn truy cập được;
  không khẳng định đã xuất toàn bộ trước hạn. Xem `integrity-receipt.json` trong thư mục trên.
- Đã dừng Ollama và kiểm tra không còn tiến trình thí nghiệm/compute GPU lúc 11:58:11
  ngày 03/12/2026 (Asia/Saigon). Có `shutdown-receipt.json`; chưa thao tác kết thúc
  hợp đồng/tính phí trên trang nhà cung cấp. Không xóa dữ liệu máy thuê.
- Phân tích ngoại tuyến: `data/reports/labor-a-gpu-300-v003-analysis-v001/README.md`.
  Kèm toàn bộ metric/CI CSV, kiểm toán raw, biểu đồ và hồ sơ `judge-error-preserved/`.
  Đã tái tính 1.020 dòng Dev+Test, đối chiếu hash và span; không gọi model/embedding.
- Các điểm Judge chưa được người chấm xác nhận. Unsupported Premise bão hòa100%
  trên cả ba hệ thống, không dùng xếp hạng. Báo cáo gốc giữ nguyên cả lỗi và giới hạn.
- Công cụ phân tích: `scripts/analyze-rental-benchmark.py` (chỉ đọc artifact, không inference).
  Metric bổ sung đã tính trên đủ900 bản ghi, giữ nguyên báo cáo cũ tại:
  `data/reports/labor-a-gpu-300-v003-supplementary-metrics-v001/README.md`.
  Công cụ chạy lại: `scripts/score-saved-rag-metrics.py` (chọn thư mục output mới).
  Có Precision/F1 retrieval trước/sau Agent, MRR kiểm tra lại, ROUGE-L và
  METEOR-exact-vi; protocol tiếng Việt thích nghi được công khai, không gọi là
  điểm official ViLegalExpert. Không inference local và chưa đo BERTScore.
  Protocol thực thi: [rented-gpu-benchmark.md](docs/offices/rented-gpu-benchmark.md).
  Các trạng thái worker trong những mục dưới đây là lịch sử, không phải tác vụ đang chạy.


## Tiếp tục ngày 02/12/2026

- BGE-M3 INT8 trên corpus v002 đã hoàn tất: 7.364 chunks, dev40 × 2 = 80 kết quả,
  400 đoạn trích khớp nguồn. Đã khắc phục lỗi UTF-8/khóa file trên Windows.
- Đã chạy lại smoke trên dữ liệu restore: ranking/metric của 80 kết quả TF-IDF
  khớp bản đóng băng; graph giữ nguyên candidate.
- Benchmark mở rộng đã kiểm toán 1.402 câu hình sự hợp lệ từ các split public
  của ViLegalExperts cùng revision đã pin. Bộ local mới có 1.200 test + 40 dev;
  không phải protocol test chính thức. Tách riêng câu từng được đo trước đây.
- Tập 1.050 pass mới đã được kiểm lại bằng validator đóng băng của snapshot.
  Chính sách bảo thủ bổ sung 134 hồ sơ; corpus nghiên cứu mới có 786 hồ sơ,
  844 điều luật và 8.716 chunks. Hồ sơ chưa đạt vẫn được giữ ở danh mục deferred.
- Dense index 8.716 chunks và Ontology BGE mới đã xong (104 cụm). Graph hợp nhất
  có 24.717 nodes/40.058 edges, toàn bộ vẫn candidate, không đổi gate production.
- Retrieval mới đã xong: 120 lượt trên dev40 và 3.600 lượt trên 1.200 test.
  Recall@5 theo điều luật (n=785): vector 0,5987; naive graph 0,5363;
  project graph 0,4637. Theo văn bản (n=415): 0,7904; 0,6506; 0,6506.
  Đây là kết quả retrieval, chưa phải kết luận chất lượng trả lời/lập luận.
- QA local và bộ chấm đã smoke thành công trên mẫu thật. Kiểm tra context của
  toàn bộ 3.720 đầu vào không phát hiện vượt giới hạn; ngân sách tối đa 8.192 tokens.
  **Chưa hoàn tất generation dev240 và test7.200 kết quả của sáu phương án.**
  Checkpoint 08:24 ngày 02/12/2026 (Asia/Saigon): đã lưu 18/240 kết quả dev
  sau generation và judge (3 câu qua đủ 6 phương án), không có lỗi request/judge;
  test QA vẫn 0/7.200, driver lock đang hoạt động. Đã kiểm tra tiếp tục từ
  checkpoint. Cache runtime được giới hạn 256 MiB để
  chạy dài; không đổi weights/sampling/context/KV type. Xem `status` để lấy số mới.
- Bộ hồi quy 71 tests: 70 đạt, 1 bỏ qua theo điều kiện Windows; sau tối ưu replay,
  17 tests benchmark tiếp tục đạt. Kiểm toán 7.360 file cũ chỉ đổi progress cache
  dự kiến, không đổi corpus/index/vector/kết quả cũ, không xóa dữ liệu.
- Entry point mới: `scripts/continue-kb-handoff.py`; protocol và metric:
  [criminal-research-benchmark.md](docs/offices/criminal-research-benchmark.md).
  Retrieval đo thật: `data/runs/labor-a-benchmark-1200-v001/`. Run QA mới dùng
  `data/runs/labor-a-benchmark-1200-v002/`, tái sử dụng retrieval sau kiểm tra
  hash/offset/metric; không tính lại embedding. Artifact thật không vào Git.
- Dịch vụ model local: `scripts/start-local-qa-service.ps1` (WSL Ubuntu, cổng
  loopback 11435, cloud/pruning tắt). Không chạy thêm nếu dịch vụ đang hoạt động.
  Theo dõi bằng `scripts/continue-kb-handoff.py status`; `resume` giữ các kết quả
  đã lưu. Dev có lỗi thì dừng, không tự retry request chưa rõ hoặc mở test QA.
- Extraction giữ dừng; không dùng API trả phí, đổi active pointer hoặc tự nâng
  verified/production_ready. Những phần dưới đây mô tả trạng thái lịch sử khi bàn giao.

Đọc file này trước khi chạy. Nhánh làm việc chính: **office-khang** tại https://github.com/tvvietanh/Legalgraphrag/tree/office-khang. Mục tiêu tiếp theo là hoàn thiện KB và so sánh sáu phương án trên benchmark hình sự ViLegalExperts. Extraction và tiến trình BGE đã dừng theo yêu cầu người dùng, kể cả khi API còn usage. Không tự chạy lại extraction hoặc gọi API trả phí.

## Mã nguồn và dữ liệu cần lấy

- Mã nguồn/đặc tả dữ liệu của release: `ae10054`.
- Dataset **private**: https://huggingface.co/datasets/legalgraphrag-teamm/vn-legalgraphrag-data/tree/fd8d7a7f07a24ca0f41cb7c5b5adf18bca2dfba9/releases/kb-handoff-20261201-v001
- Revision dữ liệu bất biến: `fd8d7a7f07a24ca0f41cb7c5b5adf18bca2dfba9`.
- Cấu hình tải và SHA-256: [config/kb-handoff-release.json](config/kb-handoff-release.json).
- Cách cài, tải, kiểm chứng và tiếp tục: [docs/offices/kb-handoff-restore.md](docs/offices/kb-handoff-restore.md).
- Công việc tiếp theo và protocol sáu mô hình: [docs/offices/kb-handoff-next-steps.md](docs/offices/kb-handoff-next-steps.md).
- Prompt cho Codex tài khoản khác: [docs/offices/kb-handoff-prompt.md](docs/offices/kb-handoff-prompt.md).
- Tuân thủ [AGENTS.md](AGENTS.md), [conventions.md](conventions.md), [bản đồ mã nguồn](docs/offices/source-code-map.md).

Không cần sao chép thư mục `.worktrees/office-khang` vào clone mới. Trong clone nhánh này, mã nằm trực tiếp ở `src/`, `scripts/`, `config/`. Một số receipt lịch sử còn đường dẫn máy cũ hoặc wrapper `.worktrees/...`; giữ nguyên để kiểm toán, dùng lệnh portable trong hướng dẫn mới.

## Đã có gì

| Phạm vi | Số lượng / trạng thái |
|---|---|
| Hồ sơ local duy nhất đạt technical_pass | **6.451**, chưa tính kết quả riêng trên máy laborB |
| Snapshot ban đầu | 5.401 hồ sơ, giữ nguyên nguồn/request/response/output/validation |
| Pass mới ngoài snapshot | **1.050**, đóng băng riêng và revalidate 1.050/1.050 |
| Corpus dùng dựng KB hiện tại | **652 hồ sơ + 844 điều luật đầy đủ**, 1.496 tài liệu, 7.364 chunks |
| Pass chưa dùng cho KB, trừ hai hồ sơ bị loại | **5.797** = 4.747 tạm + 1.050 mới |
| Danh mục tạm trong snapshot cũ | 664 thiếu metadata số/ngày; 4.083 còn cảnh báo validator |
| Loại khỏi KB theo yêu cầu người dùng | cbba:334160, cbba:70512; vẫn giữ toàn bộ nguồn |
| Mapping | 5.399 nhóm tài liệu tạm; 32 liên kết kháng cáo ứng viên; 31 nhóm nhiều tài liệu giữ cùng split; chưa xác nhận cùng vụ việc |
| KB ba tầng | Fact 11.880 nodes/22.637 edges; Rule 9.348/8.504; Ontology 12.660/25.897 |
| Graph hợp nhất | **22.008 nodes / 34.401 edges** |
| Benchmark | **200 test + 40 dev**, nhãn upstream chưa được rà soát pháp lý local |
| Pilot đã chạy | TF-IDF/naive graph trên 40 dev, 80 kết quả, 400 đoạn bằng chứng khớp nguồn, không gọi API |
| BGE-M3 INT8 | Dừng giữa chừng; cache phủ 2.630/7.364 chunks, 2.458 text duy nhất. Checkpoint hiển thị 2.624; chưa hoàn tất dense index/dev40 |

`technical_pass` chỉ là qua kiểm tra kỹ thuật. Tất cả tầng graph hiện là **candidate**, `verified=false`, `production_ready=false`. Chưa có checklist điều luật được duyệt; chưa hoàn tất kiểm tra hiệu lực/áp dụng luật. Bốn biến thể Graph + Agent đang bị chặn có chủ đích; không sửa cờ để tạo điểm benchmark giả.

Corpus v002 đã sửa 756 ngữ cảnh luật từng chỉ có tiêu đề. Không dùng corpus/KB v001 làm đầu vào active. Bộ benchmark gốc được giữ nguyên; corpus hiện hành dùng text đầy đủ và ràng buộc nguồn riêng.

## Ba gói dữ liệu trên HF

1. `kb-current.tar.gz`: KB/corpus v002, snapshot 5.401, policy/selection/tạm, nguồn luật và graph luật, dữ liệu benchmark, kết quả dev40 đã có.
2. `responses-new-pass.tar.gz`: snapshot 1.050 pass mới, raw response và bằng chứng/request/output/validation; xem `data/kb/labor-a-new-pass-snapshot-20261201-v001/audit/report.json`.
3. `bge-resume.tar.gz`: cache embedding, checkpoint dừng, tokenizer/config/manifest và metadata model public được pin. Không nhân bản weights ONNX; có script tải weights public và xác minh hash.

Mỗi archive có inventory SHA-256 cho từng file; revision HF và hash archive được pin trong config. Release giữ đủ 6.451 pass; hồ sơ tạm/loại không bị xóa. Các lỗi kết nối/validation_failed khác vẫn ở workspace gốc, không được coi là pass và không nằm trong release pass này. Credentials không được bàn giao; tài khoản khác phải được cấp quyền đọc dataset private.

## Trạng thái khi bàn giao

LaborA dừng tại job22 (`operator_stopped`, `driver_active=false`), 7.867 hồ sơ đã ghi nhận mọi trạng thái, **không phải 7.867 pass**. Phạm vi phân công lịch sử136.558; toàn corpus279.464. Không đổi thành phạm vi27.000 và không dùng lại dữ liệu phân công như bộ benchmark.

Ledger local cuối: accounted56.423.377 / limit79.979.512. Đây là cơ chế hạch toán/giữ chỗ local, không phải xác nhận usage trên dashboard nhà cung cấp. Không đặt lại ledger/budget để khởi chạy tiếp khi chưa có yêu cầu mới.

BGE đã dừng, chưa có kết quả so sánh dense hoàn chỉnh. Ontology hiện dùng lexical TF-IDF/signed-hash256 và clustering; không gọi đó là semantic BGE Ontology. Không có đáp án sinh bởi mô hình trong pilot40dev này.

## Kiểm chứng

- Bộ kiểm thử nguồn: **563 tests pass**; bốn test release được chạy lại sau bổ sung kiểm tra file đã khôi phục, đều pass.
- Bản restore riêng: **54.630 file**, tất cả hash/size khớp; các tầng graph đọc lại đúng số nodes/edges và vẫn unverified.
- Dữ liệu thật trên bản restore: **40 dev ×2 baseline =80 kết quả**, **400 context spans** khớp nguồn; ranking và metrics khớp kết quả đóng băng. Không có model generation/API calls.
- Kiểm tra tải lại HF và hash: xem [receipt bàn giao](docs/offices/kb-handoff-validation.json).

Dữ liệu phục hồi được kiểm tra theo hash archive, inventory từng file, đồ thị và kết quả retrieval thật. Không chạy200test trong giai đoạn bàn giao. Xem receipt trong release/workspace và hướng dẫn kiểm chứng để tái lập; thời gian chạy có thể khác giữa máy.
