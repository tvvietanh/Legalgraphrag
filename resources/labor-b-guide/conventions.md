# Quy ước riêng cho laborB

Quy ước gốc `conventions.md` và `AGENTS.md` vẫn áp dụng. Nhánh nguồn chính xác
là `office-khang`; branch phát triển của laborB là `labor-b/kb-benchmark-v001`.
Không merge main/force-push hoặc sửa dữ liệu/ledger của laborA.

- Tên thư mục/file mới thường, dấu gạch ngang, không khoảng trắng; module
  Python dùng snake_case. `README.md` giữ tên chuẩn. Tên zip `guide-for-laborB.zip`
  là ngoại lệ được người dùng yêu cầu.
- `src/vnlegal/`: code tái sử dụng; `scripts/`: CLI; `config/`: cấu hình không
  secret; `prompts/`: hợp đồng model; `tests/`: fixture tổng hợp.
- Hướng dẫn bàn giao ở `resources/labor-b-guide/`; không tạo một source tree
  không liên quan dưới kb-building hay benchmark-building. Hai thư mục đó là
  entry point và nhiệm vụ, còn code thư viện ở src/.
- `data/handoff/kb-5000-workspace/`: input snapshot bất biến; `data/workers/labor-b/`:
  phân công request riêng; `data/kb/labor-b-<topic>-v001/`: KB/index; `data/runs/labor-b-<topic>-v001/`:
  kết quả. Không ghi đè snapshot/corpus hoặc tái sử dụng output cho cấu hình khác.
- `docs/drafts/p5-graph/`, p6-agent/, p7-benchmark/, p8-evaluation/: ghi thiết kế
  và kết quả tiếng Việt. `docs/offices/` tiếng Anh chỉ cho thiết kế đã thống nhất.
- Giữ source_id, SHA256, span và law version. Không gán verified/approved/gold
  từ response kỹ thuật. Query/test labels không vào retrieval corpus/prompt.
- Ngân sách benchmark và extraction tính chung 30M của laborB; không tự đặt
  lại ledger hay tự tăng hạn mức. Không sửa timeout/rate/budget để che lỗi.
- Trước bàn giao: test thích hợp, kiểm diff/secret, mô tả code đã chạy, kết quả,
  giới hạn và blockers. Không đưa dữ liệu người thật/response thật vào fixture.

Commit theo mẫu gốc: `develop(benchmark): Add ...`, `verify(agent): Test ...`.
Chỉ stage danh sách file cụ thể; bảo toàn thay đổi chưa commit của đồng nghiệp.
