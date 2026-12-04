# Gói dữ liệu nghiên cứu vanh0-v001

Người dùng yêu cầu công bố gói dữ liệu nghiên cứu trên nhánh `vanh0` ngày
04/12/2026. Đây là ngoại lệ được cho phép cho snapshot này đối với quy ước
giữ dữ liệu ngoài Git. Không thay đổi chính sách bảo vệ khóa đăng nhập.

Gói gồm **23.178 file, 2.008.583.846 byte trước nén** thuộc các thư mục:

- `data/kb/`: corpus hiện dùng, extraction records, Fact/Rule/Ontology và index.
- `data/benchmarks/`: dữ liệu benchmark đã lưu, bao gồm bộ chính, Dev và bộ mở rộng.
- `data/runs/`: kết quả, raw response, checkpoint và metadata đã có.
- `data/reports/`: báo cáo benchmark, metric bổ sung và kiểm toán DATA/KB.
- `data/reviews/` và `data/reference/`: dữ liệu review và tài liệu tham khảo.

Việc có bộ câu hỏi mở rộng trong gói không có nghĩa đã chạy thêm 100 câu.
Giữ nguyên mọi trạng thái candidate, chưa duyệt và lỗi Judge của dữ liệu gốc.
Không chạy lại model, embedding hoặc benchmark khi tạo gói.

Đã loại model weights, runtime, môi trường Python, công cụ, khóa SSH/API,
log có tên liên quan đến credential, token ledger, thư mục validator sao chép,
backup-history, sync staging, các bản restore/handoff/worker, backup và gói
truyền dữ liệu trùng lặp. Đây là gói nghiên cứu được chọn, không phải bản sao
đầy đủ của toàn bộ máy. Một số manifest gốc vẫn tham chiếu các snapshot hoặc
model không nằm trong gói; cần khôi phục chúng riêng nếu chạy lại bước đó.

## Kiểm tra và khôi phục

Archive gzip/tar được chia thành các phần tối đa 90 MiB để từng file phù hợp
giới hạn GitHub, không sử dụng Git LFS. Phải tải đủ mọi phần, `files.jsonl`
và `manifest.json`. Có thể clone nhánh:

```powershell
git clone --branch vanh0 https://github.com/tvvietanh/Legalgraphrag.git
cd Legalgraphrag
python scripts/restore-research-data.py
```

Lệnh trên chỉ kiểm tra hash các phần nén, danh mục và toàn bộ file bên trong;
không giải nén ra đĩa, không gọi mạng hoặc model. Để khôi phục dữ liệu:

```powershell
python scripts/restore-research-data.py --destination ./restored-research
```

Dữ liệu xuất hiện trong `restored-research/data/`. Thư mục đích phải trống hoặc
chưa tồn tại. Công cụ từ chối ghi đè dữ liệu đang có; không tự chép đè vào
`data/` của dự án. Không sửa nội dung archive hoặc `files.jsonl`.

## Kiểm chứng

`manifest.json` ghi dung lượng, commit code trước khi đóng gói, phạm vi loại
trừ và SHA-256 từng phần archive. `files.jsonl` ghi đường dẫn, dung lượng và
SHA-256 từng file gốc. Quá trình đóng gói kiểm tra lại hash đầu vào; quá trình
kiểm tra archive đọc lại toàn bộ nội dung để đối chiếu danh mục.

Đã quét mẫu khóa thông dụng và giá trị credential khai báo trực tiếp trên các
file được chọn; không phát hiện mẫu khóa sau khi loại trừ. Quét bằng pattern
không tương đương kiểm chứng đầy đủ mọi thông tin nhạy cảm. Gói vẫn chứa văn
bản nghiên cứu và raw response theo phạm vi công bố người dùng đã chọn.

Kiểm tra tính toàn vẹn không phải xác nhận tính đúng đắn pháp lý. Trường
`verified=false` và `production_ready=false` của gói không được tự nâng.
