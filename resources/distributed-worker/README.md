# Chạy trích xuất trên một máy

Gói này chỉ chứa phần hồ sơ được phân công cho worker trong `assignment.json`.
Hai gói labor-a/labor-b có mã hồ sơ không giao nhau. Không chạy cùng một gói
trên hai máy; khóa local không điều phối được hai bản sao ở hai máy khác nhau.

Ngân sách mới là **30.000.000 token cho gói này**, không đặt lại khi đổi key
hoặc chạy lại. Đây là giới hạn phần mềm; số dư nhà cung cấp có thể thấp hơn.
Nếu dùng chung key, hai máy cùng tiêu thụ một số dư và cùng chịu rate limit.

## Chuẩn bị (Python 3.10+, Linux)

Giải nén gói của bạn, chuyển vào thư mục chứa README này:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash run.sh verify
bash run.sh configure
```

`configure` hỏi API key bằng chế độ ẩn. URL đã được cấu hình sẵn. Không gửi
key vào Git hoặc log. Gói phân phối không chứa key thật. Có thể nhập từ file
JSON local bằng `bash run.sh configure --credentials-file /duong/dan/key.json`.
File phải có đúng `base_url` và `api_key`; URL phải giữ nguyên.

## Chạy, xem tiến độ và tiếp tục

```bash
bash run.sh plan
bash run.sh run
```

Để xem status trước/sau, tiến độ và mã HTTP lỗi trực tiếp, đồng thời lưu log:

```bash
bash run-live.sh
```

Số request đồng thời đọc từ cấu hình đã pin. Nếu có `max_cases`, worker dừng
ở số hồ sơ đã ghi nhận đó, gồm cả lịch sử của chính worker và các lượt lỗi;
đầu vào bị chặn không tính vào số này. Hạn mức token vẫn có thể làm dừng sớm.

Chạy lệnh status trong terminal khác:

```bash
bash run.sh status
```

Mỗi nhóm tối đa **15 request đồng thời**. Đợi cả nhóm nhận response hoặc lỗi,
nghỉ **2 giây**, rồi gửi nhóm tiếp theo. Không phải gửi thêm 15 request mỗi 2 giây.
Hồ sơ được chuẩn bị theo chunk 500 để không cần tạo toàn bộ prompt trước.

Nếu muốn lưu log:

```bash
set -o pipefail
bash run.sh run 2>&1 | tee -a data/worker.log
```

Để tạm dừng an toàn, dùng terminal khác:

```bash
bash run.sh stop
```

Đợi status báo `driver_active: false` và không còn request đang chờ. Để chạy
tiếp, dùng lại `bash run.sh run`. Sau mất điện/lỗi, giữ nguyên thư mục và chạy
lại cùng lệnh. Response hoàn chỉnh có bằng chứng local được phục hồi; kết quả
không chắc chắn được giữ để đối soát, không tự gửi lại POST.

Lỗi chất lượng không dừng toàn bộ tập. Hết ngân sách, lỗi xác thực/quota hoặc
lỗi lưu trữ sẽ dừng để kiểm tra. Khi đổi key: stop, đợi dừng, configure rồi run;
checkpoint và token ledger vẫn giữ nguyên. Không xóa ledger để làm mới hạn mức.

## Xem kết quả

```text
data/runs/request-corpus-v001/state.json
data/runs/request-corpus-v001-job-00001/summary.json
data/runs/request-corpus-v001-job-00001/error-batch.json
data/runs/request-corpus-v001-job-00001/responses/<request-id>/raw-content.txt
data/runs/request-corpus-v001-job-00001/responses/<request-id>/raw-response.sse
data/runs/request-corpus-v001-job-00001/responses/<request-id>/output.json
data/runs/request-corpus-v001-job-00001/responses/<request-id>/validation.json
```

Các chunk tiếp theo có số job tăng dần. Số hồ sơ được phân công gồm cả đầu vào
có thể bị chặn; `completed_ready_scope` không có nghĩa tất cả hồ sơ đều có response
hoặc đều đạt chất lượng. Status `cases_previously_recorded` cũng gồm lượt lỗi.

## Gửi kết quả về máy điều phối

Dừng và đợi hết request trước khi xuất:

```bash
bash run.sh export-results
```

Gửi file `results-<worker>.tar.gz` cùng SHA256 được in ra cho người điều phối.
Archive kết quả có response/checkpoint/ledger, không có API key. Không gửi toàn
bộ thư mục đã configure vì thư mục đó có credential local.

Không sửa danh sách hồ sơ, nguồn dữ liệu, code hay `assignment.json` trong một
lượt chạy. Muốn chia lại phần chưa chạy, trả checkpoint về điều phối để thu hồi
phân công cũ trước; không tự chuyển mã hồ sơ sang gói của người khác.
