# Bàn giao LegalGraphRAG — 01/12/2026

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
