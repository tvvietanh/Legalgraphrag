# Chạy tiếp đợt 500 sau sửa kết nối/request

## Quyền và điểm bắt đầu

Người dùng yêu cầu tiếp tục sửa kết nối/request và chạy các phần còn lại
của cohort500. Giữ nguyên 500 ID, input đã pin, GPT6.1-Sol, IPv4 + SSE,
batch5 chạy tuần tự và ledger chung10M. Không gửi lại cbba:1393488 hoặc
cbba:1758369: hai kết quả uncertain và khoản giữ vẫn còn nguyên.
Không thêm critic, benchmark, push Git hay upload dữ liệu.

Lúc tiếp tục: đã xử lý6ID, usage20.907token; còn494ID chưa gửi, gồm486ready
và8input_blocked. Gate batch đầu đã ghi riêng3output đối chiếu và2uncertain,
không coi uncertain là đã kiểm chứng. Toàn bộ output vẫn là candidate.

## Khởi chạy và sửa launcher

GET health qua IPv4 thành công, thấy model cần dùng trong catalog12model.
Không có stop-file, checkpoint cho phép tiếp tục.

Lần thử nohup trong công cụ exec không giữ child sau khi lệnh ngoài kết
thúc: lock không được giữ, log trống. Không tính đây là worker chạy và không
phát sinh request từ lần thử này. PID namespace-local đã được chuyển vào
launch-attempts, không dùng nó để điều khiển process trên host.

Đã chạy worker bằng exec session được quản lý với lệnh continue. Status xác
nhận runner_active=true, checkpoint chuyển running và có raw SSE được ghi
dần. Worker thực tế này tiếp tục dùng nguyên cấu hình đã sửa.

Wrapper được bổ sung `start --foreground`, giữ process trong managed session
và tee log vào worker.log. Kiểm thử fixture xác nhận log và exit code lỗi
được truyền ra đúng, không gọi API. Tổng385unit tests đạt. AGENTS.md lưu
quy ước không dùng thông báo/PID đơn thuần làm bằng chứng worker còn sống.

```bash
# Trong môi trường exec cô lập, giữ đây là long-running managed session:
bash .worktrees/office-khang/scripts/run-extraction-500.sh start --foreground

# Chỉ kiểm tra, không khởi chạy thêm worker:
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
```

Trong terminal thông thường của người dùng vẫn có start dùng nohup. Lock
runner chặn các worker trùng; đừng mở thêm worker khi status đã active.

## Kết quả quan sát ban đầu

cbba:1883554 đã nhận HTTP/SSE hoàn chỉnh, DONE/usage hợp lệ, 5.188token,
105,731giây. Dữ liệu bị gắn unsupported_literal nên giữ riêng; runner tiếp
tục ID mới, không gửi lại hoặc nhầm đây là lỗi mạng. Headers/content đầu
khoảng64,93giây, body đọc tiếp40,79giây. Đã quan sát raw SSE/content ghi
trên disk trong lúc request chưa kết thúc.

Mốc quan sát 13:44 ngày28/11/2026 giờ Việt Nam: đã nhận5response mới, tổng
20.939token thêm. Tất cả có SSE/DONE/usage hợp lệ và file validation. Trong
đó2technical_pass,3validation_failed do unsupported_literal; chưa có lỗi
kết nối mới trong5lượt đã hoàn tất. Batch2 đã đủ5ID (gồm1ID chạy ở lượt
xác nhận trước), kết quả3technical_pass/2validation_failed. Batch3 đang chạy.
Usage toàn cohort ở mốc này41.846token; đây là usage đã nhận, chưa tính
request đang chờ. Kiểm tra SQLite read-only xác nhận vẫn đúng2request
uncertain của cohort, khoản giữ tổng31.772token không bị xóa/gửi lại.
File continuation-observation.json lưu bằng chứng của mốc quan sát.

Đây là ghi nhận ban đầu của lượt tiếp tục, không phải báo cáo hoàn thành
500ID. Trạng thái hiện tại và số lượng mới lấy ở summary/checkpoint/status.
Khi lỗi dịch vụ/usage/budget thì dừng và giữ kết quả chưa rõ; lỗi schema/
dẫn chứng được gom vào error-batch, không tự gọi lại model để sửa.

## File kiểm tra

Workspace gốc `data/runs/kb-extraction-500-v001/`:

- summary.json/checkpoint.json: tiến độ, usage, budget, điểm tiếp tục.
- responses/cbba-ID/: raw-response.sse, raw-content.txt, output.json,
  validation.json và metadata.json.
- error-batch.json: các kết quả lỗi/có cờ; giữ nguyên source/output gốc.
- health-checks.jsonl: health GET trước batch; managed-session.json: thông
  tin tham khảo phiên exec. Lock trong status mới xác nhận worker đang chạy.

Code nằm trong worktree office-khang. Dữ liệu local trên không đưa vào Git.

## Rà soát và giới hạn an toàn sau HTTP 502 — 28/11/2026

Người dùng yêu cầu sửa và báo cáo sau khi quan sát nhiều request lỗi. Phạm
vi lần sửa này là kiểm tra offline và bổ sung cơ chế giới hạn; chưa chạy
thêm generation, chưa thử lại request bất định, chưa đổi nhà cung cấp/model.

### Kết quả kiểm tra dữ liệu đã lưu

- Đã thử gửi 40 hồ sơ: 19 technical_pass, 18 validation_failed và 3
  request_uncertain. Tỷ lệ bất định quan sát là 3/40 (7,5%); không dùng mẫu
  này làm cam kết về tỷ lệ lỗi dài hạn của dịch vụ.
- 37 đầu ra đã nhận được kiểm tra lại với source/map đã xác nhận hash.
  Trạng thái và flags trùng kết quả đã lưu, không sửa output/validator.
- Trong 18 đầu ra không đạt: 17 có unsupported_literal, 1 sai kiểu dữ liệu
  theo schema. Có 38 vị trí unsupported_literal: 19 vị trí tìm thấy chuỗi
  nguyên văn ở segment khác, 19 không tìm thấy chuỗi nguyên văn trong toàn
  bộ segments đầu vào. Không có vị trí chỉ khác khoảng trắng/Unicode theo
  phép đối chiếu NFC và gom khoảng trắng của báo cáo.
- Phân loại trên chỉ kiểm tra chuỗi và dẫn chứng, không chứng minh một
  tình tiết sai sự thật. Chưa tự sửa evidence_ids hoặc diễn giải lại giá trị.
- Usage của cohort đã nhận là 183.522 token, không bao gồm phần chưa biết
  của 3 request bất định. Ledger dùng chung có request từ lượt khác, không
  lấy tổng ledger làm chi phí của riêng cohort này.

Các lỗi request cộng dồn gồm URLError, HTTP 524 và HTTP 502. Lỗi 502 mới
nhất xuất hiện khi mở response sau khoảng 0,3 giây; không nhận content hay
usage. HTTP 502 cho thấy lỗi dịch vụ/gateway, chưa xác định được nguyên
nhân gốc phía nhà cung cấp. Health GET catalog thành công không chứng minh
generation sẵn sàng. Sửa local không bảo đảm loại bỏ 502/524.

### Thay đổi đã triển khai

- Mặc định mỗi lần chạy tối đa 5 request mới, kể cả start/continue; phạm vi
  selection vẫn là 500. Không có vòng lặp tự mở phiên chạy tiếp.
- Mỗi phiên mặc định giới hạn tổng reservation ở 100.000 token. Trước POST,
  runner tính cùng công thức reservation với ledger và dừng nếu request kế
  tiếp vượt hạn mức. Không hoàn lại reservation trong hạn mức phiên sau
  request thành công, nhằm giữ giới hạn thận trọng. Đây là hạn mức ước tính
  local, không phải trần hóa đơn/token do nhà cung cấp cưỡng chế.
- Giữ nguyên dừng ngay khi một request gặp lỗi và không tự retry POST.
  Khoản giữ cho uncertain và cơ chế tránh gửi trùng vẫn được bảo toàn.
- Kiểm tra cửa sổ 5 đầu ra gần nhất trước khi chạy và sau mỗi đầu ra mới;
  nếu ít nhất 50% validation_failed/parse_failed thì paused_quality_review.
  Với cửa sổ 5, ngưỡng thực tế là từ 3/5 đầu ra lỗi. Không tính input_blocked
  hoặc request_uncertain vào mẫu đánh giá chất lượng.
- Chỉ cờ `--acknowledge-quality-review` sau khi đã xem xét mới cho mở lại
  lượt bị chặn chất lượng; lượt đó vẫn áp dụng ngưỡng trên đầu ra mới.
- `status` bổ sung pause_reason, session_safety và quality_gate.
- `report` kiểm tra lại dữ liệu offline và ghi báo cáo JSON có timestamp,
  hash summary/checkpoint vào safety-reports; không gọi API, không đọc khóa,
  không thay thế raw/output/validation/checkpoint cũ.

Tham số Python để cấu hình là `--max-new-requests` và
`--max-session-tokens`. Không tăng giới hạn mặc định chỉ để bỏ qua điểm dừng.
Người vận hành cần duyệt riêng một lượt thử nhỏ trước khi chạy tiếp. Trạng
thái stopped_requires_reconciliation hiện tại vẫn yêu cầu xử lý skip-uncertain
bằng cơ chế đã có; không thể dùng cờ duyệt chất lượng để vượt chặn này.

```bash
# Chỉ đọc trạng thái và tạo báo cáo offline, không chạy generation:
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
bash .worktrees/office-khang/scripts/run-extraction-500.sh report
```

### Bằng chứng và giới hạn xác nhận

Báo cáo local ban đầu:
`data/runs/kb-extraction-500-v001/safety-reports/20261128T074136920512Z.json`.
Không đưa dữ liệu thật hoặc ID hồ sơ từ báo cáo vào tài liệu Git.

396 unit tests offline đạt, gồm kiểm tra luồng runner thực với client giả:
mặc định dừng sau 5 request; trần reservation chặn trước client; chất lượng
kém chặn request thứ 6 ngay cả khi cấu hình số request lớn hơn; đầu ra lỗi
trong lịch sử chặn trước khi nạp credentials; HTTP 502 dừng sau đúng 1 lần
gửi. Các kiểm thử ledger và khôi phục cũng đạt. `git diff --check` đạt.

Sau sửa, status thực vẫn là stopped_requires_reconciliation,
runner_active=false, processed=40 và post_attempts=40. Không phát sinh
generation để xác nhận endpoint; chưa đánh giá lại độ ổn định nhà cung cấp.
Chưa có output được nâng thành verified và chưa tự chữa nội dung không đạt.

Trước lượt chạy trả phí kế tiếp, cần rà mẫu các trường literal/schema để
thiết kế sửa prompt hoặc cách gắn dẫn chứng trên một phiên bản thử riêng.
Không sửa input đã pin trong cohort hiện tại hoặc nới validator để cho qua
lỗi. Nếu các lượt thử nhỏ sau đó vẫn lặp lại 502/524, cần đánh giá endpoint
hay nhà cung cấp trước khi tăng quy mô.

## Runner thử nghiệm nhận đủ 50 response

Người dùng giữ phương án một hồ sơ/request, yêu cầu tạo Python và bash
wrapper để tự chạy cho tới khi nhận đủ 50 response; request lỗi được ghi
riêng rồi bỏ qua, không dừng vì chất lượng. Chỉ tạo và kiểm thử code trong
lần này, chưa khởi chạy generation.

Script mới `scripts/run-request-probe-50.py` và wrapper
`scripts/run-request-probe-50.sh` hoạt động riêng với runner cohort cũ:

- Chọn hồ sơ ready chưa gửi trong cohort 500 đã pin. Loại các case đã có
  trong summary cũ, summary thử nghiệm và các request ID đã có trong ledger,
  kể cả succeeded/uncertain/reserved. Không gửi lại ba request bất định cũ.
- Mục tiêu là 50 response mới, không phải 50 lần gửi. Nếu có request lỗi,
  tiếp tục chọn hồ sơ mới; tổng lượt gửi có thể lớn hơn 50.
- Response được tính khi transport/model/usage hợp lệ đã nhận đầy đủ.
  Parse/schema/chất lượng không đạt vẫn tính một response và vào nhóm lỗi
  chất lượng. Kết thúc do output cap vẫn là response đã nhận, ghi riêng
  incomplete_output; không coi đó là trích xuất hoàn chỉnh. Stream thiếu
  DONE, timeout hoặc thông tin model/usage không hợp lệ không tính đủ response.
- Một worker, SSE, IPv4, GPT6.1-Sol theo manifest; cap 4.096 token,
  max_input_bytes=50.000, timeout thao tác mạng 300 giây. Không đặt
  temperature/top_p riêng. Mặc định nghỉ 20 giây sau mỗi lượt POST trước lượt
  kế tiếp, cả sau request lỗi. Tôn trọng Retry-After dạng số giây nếu có.
- Không tự retry POST, không dừng theo tỷ lệ quality lỗi, không có giới hạn
  cố định 50 lần thử. Hết input hoặc ngân sách thì báo chưa hoàn thành bằng
  exit code 2. Ngân sách thử nghiệm mặc định 1.500.000 token đã dùng/giữ,
  kiểm tra reservation request kế tiếp trước gửi; vẫn tuân thủ ledger chung
  10M. Không coi đây là trần hóa đơn được provider cưỡng chế.
- Lock dùng chung với runner cũ ngăn hai worker cùng chạy. Checkpoint cohort
  cũ không bị sửa; dùng runner thử nghiệm để xem tiến độ thử nghiệm. Trong
  lúc probe chạy, lock active ở status cũ không có nghĩa cohort cũ đang tiến.
- SIGINT/SIGTERM yêu cầu dừng sau request hiện tại; stop-file của probe cũng
  được kiểm tra trong lúc nghỉ. Khi chạy lại cùng lệnh, tiếp tục số response
  còn thiếu, giữ nguyên uncertain/requesting cũ, không gửi lại. Request đang
  ở trạng thái requesting sau process crash được chuyển uncertain.
- Lỗi lưu trữ hoặc cấu hình vẫn phải dừng, vì không thể bảo đảm lưu kết quả.
  Mỗi lần resume phải dùng cùng cấu hình; status không cần lặp tham số cũ.

Chạy từ workspace gốc:

```bash
# Offline: xem cấu hình, số input còn lại và reservation, không đọc khóa:
bash .worktrees/office-khang/scripts/run-request-probe-50.sh plan

# Bắt đầu generation trả phí; giữ terminal mở. Chạy lại cùng lệnh để resume:
bash .worktrees/office-khang/scripts/run-request-probe-50.sh run

# Terminal khác, chỉ đọc trạng thái:
bash .worktrees/office-khang/scripts/run-request-probe-50.sh status
```

Artifacts local tại `data/runs/request-probe-50-v001/`: summary.json gồm
cấu hình, số response/lượt gửi, usage, accounted_tokens và thống kê thời
gian; error-batch.json tách lỗi request/chất lượng/input;
responses/<request-id>/ giữ raw stream/content, metadata và validation.
Metadata có UTC bắt đầu/kết thúc, thời gian request, headers/first content
từ transport, thời gian wire đầu tiên và khoảng im lặng wire quan sát lớn
nhất. Các chỉ số wire đo tại client, không tách được thời gian xếp hàng và
thời gian model suy luận ở upstream. Không sao chép dữ liệu thật vào Git.

Plan offline tại thời điểm viết thấy 452 hồ sơ ready chưa gửi, ngân sách
chung còn 9.576.158 token; 50 input tiếp theo có tổng reservation 764.432
token. Đây không phải cam kết luôn nhận đủ 50 nếu dịch vụ lỗi liên tục.

## Mở rộng mẫu lên 400 hồ sơ, bảo toàn lượt thử 50

Người dùng yêu cầu tạo `.sh` mở rộng mẫu và giữ toàn bộ kết quả trước đó:
kết quả đạt vẫn giữ, kết quả chưa đạt xử lý sau. Wrapper mới
`scripts/run-request-probe-400.sh` dùng chung Python runner với chế độ
`--target-cases 400`, khác với chế độ dừng khi đủ response của lượt 50.

Mẫu cố định gồm 400 hồ sơ được thử, kể cả lỗi request hoặc lỗi chất lượng.
Lượt thử trước có 52 hồ sơ (50 response và 2 request bất định), nên cần thêm
348 hồ sơ mới; không phải gửi thêm 400 và cũng không thay hồ sơ lỗi bằng
hồ sơ khác để đạt 400 response thành công. 22 technical_pass và 28
validation_failed trước đó đều được bảo toàn. Technical_pass có thể còn cờ
cảnh báo và không đồng nghĩa verified.

Summary mới lưu snapshot các rows cũ cùng hash/provenance và artifact_dir
trỏ tới thư mục raw/output/validation gốc. Không sửa summary hoặc artifacts
của lượt 50. Raw/output mới ở `data/runs/request-probe-400-v001/responses/`;
summary.json và error-batch.json ở thư mục run mới tổng hợp cả phần cũ và
mới. Row có sample_origin để phân biệt hai giai đoạn; seed_provenance giữ
thời điểm lượt trước. started_at của summary mới là thời điểm mở rộng, không
dùng trực tiếp làm mẫu số cho throughput của toàn bộ 400 hồ sơ.

Cấu hình transport, prompt, schema và validator giữ như lượt trước để có
thể đối chiếu. Các giới hạn validator đã phát hiện chưa được sửa trong bước
này. Một worker, nghỉ 20 giây, timeout thao tác mạng 300 giây, SSE/IPv4;
không tự gửi lại uncertain và không dừng vì chất lượng thấp.

Ngân sách riêng 2.500.000 token tính cả phần đã dùng/giữ của seed, đồng
thời không vượt ledger chung 10M. Thực tế seed giữ tổng 277.485 token;
ngân sách chung còn 9.298.673 tại thời điểm kiểm tra. Nếu giữ cùng mức dùng
bình quân theo lượt thử, 400 hồ sơ cần khoảng 2.134.500 token đã dùng/giữ,
phần mở rộng khoảng 11,3 giờ tuần tự. Đây là ước lượng, không bảo đảm cho
input dài hơn hoặc dịch vụ biến động. Tổng reservation của toàn bộ 348
input là kịch bản giữ toàn phần khi không có usage, không phải dự báo tiêu
thụ: sau response thành công, ledger quyết toán về usage thực tế.

```bash
# Không gọi API; kiểm tra số hồ sơ và ngân sách:
bash .worktrees/office-khang/scripts/run-request-probe-400.sh plan

# Generation trả phí, giữ terminal mở; cùng lệnh cũng dùng để resume:
bash .worktrees/office-khang/scripts/run-request-probe-400.sh run

# Terminal khác, chỉ đọc tiến độ:
bash .worktrees/office-khang/scripts/run-request-probe-400.sh status
```

Trước khi đủ 400, hết ngân sách/input hoặc người vận hành yêu cầu dừng sẽ
ghi trạng thái chưa hoàn thành. Resume không gửi trùng hoặc sửa kết quả cũ.
Chỉ chuẩn bị script và kiểm thử offline, chưa khởi chạy API trong lần sửa.

Phạm vi thống kê: mở rộng trong cohort 500 đã sàng lọc trước đó, không phải
mẫu ngẫu nhiên mới trên toàn bộ 24.000. Giữ giai đoạn cũ để sử dụng dữ liệu,
nhưng khi suy rộng cần công bố điều kiện sàng lọc, cơ chế chọn mẫu và trọng
số; không tự coi số đo là phân phối đại diện toàn corpus. Không loại request
lỗi khỏi mẫu số khi tính tỷ lệ lỗi.

## Thử từng nhóm 5 request để đạt tổng 1.000 hồ sơ

Người dùng chọn gửi 5 hồ sơ đồng thời, chờ cả nhóm kết thúc rồi nghỉ 2 giây
trước nhóm tiếp theo. Không gửi thêm nhóm sau mỗi 2 giây khi nhóm cũ vẫn
đang chạy. Concurrency tối đa là 5; cuối lượt hoặc gần giới hạn ngân sách
có thể chỉ còn nhóm nhỏ hơn.

Kiểm tra summary thực tế: lượt cohort đầu có 40 ID, mẫu sau có 400 ID và
không giao nhau. Mẫu 400 đã bao gồm 52 lượt của pilot50. Do đó mục tiêu
tích lũy là 40 + 400 + 560 = 1.000 ID được thử trong các lượt này; không
cộng pilot50 lần nữa. Hồ sơ lỗi vẫn tính trong mẫu, không tự gửi lại.

Ba file mới:

- `scripts/prepare-request-probe-1000.py`: chuẩn bị offline phần còn thiếu,
  pin source/request/map bằng SHA-256; loại ID đã có trong các summary và
  request đã có trong ledger, loại narrative trùng trong selection cũ/mới.
- `scripts/run-request-probe-1000.py`: điều phối ThreadPoolExecutor tối đa
  5 worker theo nhóm, mỗi worker lưu raw/metadata riêng. Chỉ coordinator
  ghi summary, checkpoint trước khi worker có thể gửi POST. Chờ mọi future
  trong nhóm xong trước nhóm tiếp theo.
- `scripts/run-request-probe-1000.sh`: prepare/plan/run/status. Input đã
  được chuẩn bị trong lần triển khai này; không chạy prepare lại vào cùng
  thư mục. Không khởi chạy generation trong lần viết code.

Input đã chuẩn bị: 560 ready ID mới trong
`data/runs/request-probe-1000-v002/input-cohort/`, baseline 440, tổng mục tiêu
1.000. Nguồn compact local có 279.464 case records; selection mới vẫn là
mẫu kỹ thuật có giới hạn độ dài như trước, không tự coi là mẫu đại diện
cho một tập 24.000 chưa có danh mục riêng. 120 candidate bị chặn khi chuẩn
bị được ghi riêng, không gọi model. Cả 560 request/map/source được đối chiếu
hash; không trùng ID hoặc narrative của baseline440.

Giữ model GPT6.1-Sol, cùng hợp đồng prompt/schema, SSE/IPv4, output cap yêu
cầu 4.096 và timeout thao tác mạng 300 giây để đối chiếu. Chưa triển khai
bộ timeout headers/idle/overall tách riêng đã đề xuất trước đó; timeout này
không phải deadline tổng mỗi request. Lỗi request/schema/chất lượng được
ghi riêng và tiếp tục ID mới; không tự retry POST. Tôn trọng Retry-After;
429 không có Retry-After thì nghỉ 60 giây trước nhóm kế tiếp.

Ngân sách riêng lượt mới tối đa 3.500.000 token đã dùng/giữ, ledger chung
10M giữ nguyên. Coordinator kiểm tra tổng reservation của cả nhóm trước
dispatch, tránh việc 5 worker cùng kiểm tra thấy đủ ngân sách rồi vượt trần.
Lỗi lưu trữ/worker không xác định thì chờ nhóm đang chạy kết thúc, giữ
requesting/ledger holds để recovery và dừng gửi mới. Resume chuyển requesting
cũ thành uncertain, không gửi lại. Lock chung ngăn chạy chồng các runner.

Mặc định ngừng mở nhóm mới lúc 05:10 ngày 30/11/2026 (UTC+7), rồi chờ nhóm
đang chạy kết thúc và lưu dữ liệu. Đây là cutoff gửi mới, không phải bảo đảm
hủy server đúng 05:20; nhấn Ctrl+C cũng yêu cầu dừng sau nhóm hiện tại.

```bash
# Kiểm tra input, scope, ngân sách; không gọi API:
bash .worktrees/office-khang/scripts/run-request-probe-1000.sh plan

# Generation trả phí; giữ terminal mở. Cùng lệnh dùng để resume:
bash .worktrees/office-khang/scripts/run-request-probe-1000.sh run

# Terminal khác, chỉ đọc tiến độ:
bash .worktrees/office-khang/scripts/run-request-probe-1000.sh status
```

Kết quả mới ở `data/runs/request-probe-1000-v002/`: summary.json chứa số
case mới hoàn tất và tổng tích lũy, waves chứa thời gian từng nhóm,
error-batch.json tách lỗi request/chất lượng/input, responses/<request-id>/
chứa raw/output/metadata/validation. Kết quả 40/400/50 trước vẫn nằm nguyên
thư mục cũ, summary mới chỉ giữ provenance của baseline, không ghi đè.

Dự báo từ 5.000 lần lấy lại mẫu thời lượng của400 lượt thử: 560 hồ sơ theo
112 nhóm5, nghỉ2 giây, khoảng4 giờ nếu độ trễ không đổi khi concurrency5.
Đây là giả định chưa được kiểm chứng ở mức5; server có thể xếp hàng hoặc
tăng lỗi. Usage/hold dự kiến khoảng2,86M theo mức cũ, không phải trần hóa
đơn được provider cưỡng chế. Không mở rộng tiếp nếu chưa xem số đo thực tế.

## Runner phần còn lại theo danh sách ID xác định

Người dùng yêu cầu code chạy phần còn lại của tập khoảng24.000 hồ sơ. Đọc
summary thực tế thấy lượt mới đã hoàn tất560 case, cộng40+400 thành1.000,
không phải chỉ100. Giữ nguyên kết quả và quarantine cũ, không gửi lại.

Chưa xác định được danh mục24.000: compact release local có279.464 records.
Đã hỏi người dùng đường dẫn danh sách. Không tự chọn ngẫu nhiên24.000 hoặc
chạy toàn bộ279.464 thay cho phạm vi chưa xác nhận. Code đã viết và kiểm
thử, chưa chuẩn bị input thật hoặc gọi generation cho scope này.

`prepare-request-remaining.py` nhận bắt buộc `--case-list`: TXT mỗi dòng một
ID `cbba:<digits>`, JSON array ID/object có case_id, hoặc JSONL. Từ chối
ID trùng/sai định dạng. Pin danh sách, đọc đúng những ID thuộc scope, loại
mọi case có trong summary lịch sử kể cả failed/uncertain/input_error và
request đã có trong ledger. Narrative trùng được ghi duplicate_of. Giữ
nguyên giới hạn input/cắt narrative như các lượt trước; không âm thầm cắt
hồ sơ quá dài để cho vừa request. ID thiếu nguồn hoặc không đạt được ghi
input-blocked.jsonl để xử lý sau.

Scope luôn đối soát: số đã thử trong scope + ready mới + input bị chặn =
tổng ID yêu cầu. Manifest phân biệt mục tiêu worker ready và tổng scope;
trạng thái completed của worker không đồng nghĩa mọi ID yêu cầu đã được
trích xuất nếu còn input bị chặn.

`run-request-remaining.py` tái sử dụng wave coordinator đã kiểm thử: tối đa
5 request đồng thời, chờ cả nhóm rồi nghỉ2 giây, giữ raw/metadata, không
retry POST. Không mang cutoff ngày30/11 cũ sang lượt dài; mặc định không có
cutoff lịch, có thể truyền --stop-new-at có timezone trước lần chạy đầu.
`run-request-remaining.sh` hỗ trợ prepare/plan/run/status. Cùng lệnh run để
resume, các rows requesting cũ thành uncertain, không gửi lại. Scope status
kiểm tra hash danh sách đã pin và file input-blocked.

```bash
# Thay đường dẫn placeholder bằng file ID thật do người dùng xác nhận:
bash .worktrees/office-khang/scripts/run-request-remaining.sh prepare --case-list DUONG_DAN_DANH_SACH_ID.txt
bash .worktrees/office-khang/scripts/run-request-remaining.sh plan
bash .worktrees/office-khang/scripts/run-request-remaining.sh run
bash .worktrees/office-khang/scripts/run-request-remaining.sh status
```

Input/output mới tại `data/runs/request-remaining-v001/`. Chuẩn bị không
ghi đè thư mục đã chuẩn bị hoặc run cũ; chưa tạo thư mục thực tế này do đang
chờ scope. Mọi file điều khiển và báo cáo nằm local, không upload thêm.

Giới hạn token chung10M không đổi. Số đọc tại lúc viết: đã dùng/giữ4.454.418,
còn5.545.582. Lượt560 mới dùng1.985.314, trung bình3.545 token/case. Nếu
scope24.000 bao gồm1.000 ID đã thử và các case mới có mức tương tự,23.000
case còn lại cần khoảng81,54M token, chưa có ngân sách cho phép. Hạn mức
local của runner mặc định10M không tăng shared ledger; nó dừng khi hết
ngân sách chung. Do đó script có khả năng duyệt scope/resume, nhưng không
cam kết chạy hết24.000 dưới ngân sách10M; cần xác nhận phạm vi/ngân sách
trước khi mở rộng chi phí. Không xóa ledger, xóa uncertain holds hoặc tạo
ledger mới để vượt giới hạn đã thống nhất.

## Xác nhận phạm vi đầy đủ 279.464 và driver nhiều chặng

Người dùng đính chính24.000 thành toàn bộ279.464 hồ sơ. Phạm vi này đã rõ,
không cần file ID do người dùng tạo. Đã tạo offline scope-case-ids.txt từ
compact release đã pin, kiểm tra đủ279.464 ID không trùng và hash index.
Đối soát toàn bộ summary top-level:1.001 ID đã ghi nhận, gồm1.000 từ các
lượt chính và1 từ format comparison. Pilot50 đã nằm trong400, và400 nằm
trong tổng1.000; không cộng lại thành1.400. Còn278.463 ID chưa thử/phân loại.

`scripts/run-request-corpus.py` và wrapper `run-request-corpus.sh` quản lý
toàn scope nhưng chuẩn bị input theo chặng500 ID còn lại, tránh materialize
toàn bộ hàng trăm nghìn request trước khi có ngân sách. Mỗi chặng là run
riêng ở `data/runs/request-corpus-v001-job-00001/` rồi00002,...; global state
ở `data/runs/request-corpus-v001/`. Một lock điều phối chống hai driver trùng;
coordinator từng chặng vẫn giữ lock chung với các worker cũ.

Mỗi chặng nhận đúng danh sách chưa có trong history/blocked, chuẩn bị bằng
prepare-request-remaining.py, rồi chạy wave coordinator tối đa5 worker,
chờ cả nhóm kết thúc và nghỉ2 giây. Chặng xong mới chuẩn bị chặng tiếp theo.
Resume tiếp tục chặng dang dở, không gửi lại uncertain/requesting, không
ghi đè raw/output/metadata cũ. Chuẩn bị bị ngắt trước khi có manifest thì
giữ thư mục partial, đánh dấu abandoned_preparation và tạo chặng mới; chưa
có manifest thì worker không thể POST. Đổi source release hoặc model sau
khi pin scope bị chặn trước khi gọi model.

History giữ cả trường hợp lỗi. Input vượt bound, không có narrative rõ hoặc
trùng được đưa vào input-blocked.jsonl; driver không tự nới bound hoặc cắt
bớt nguồn để ép chạy. completed_ready_scope nghĩa đã duyệt xong các ID và
thử hết phần ready nhưng vẫn có input chặn cần xử lý sau; completed_scope
chỉ dùng khi không còn ID pending/blocked. Không suy ra output nào verified.

```bash
# Scope đã chuẩn bị trong lần viết code; lệnh này chỉ kiểm tra lại, không API:
bash .worktrees/office-khang/scripts/run-request-corpus.sh prepare
bash .worktrees/office-khang/scripts/run-request-corpus.sh plan

# Tự chuẩn bị/chạy từng chặng, không cần chạy lại thủ công giữa các chặng:
bash .worktrees/office-khang/scripts/run-request-corpus.sh run
bash .worktrees/office-khang/scripts/run-request-corpus.sh status
```

Ctrl+C yêu cầu worker dừng sau nhóm đang chạy; chạy lại cùng lệnh để resume.
`stop-requested.json` tại thư mục driver cũng được kiểm tra giữa nhóm trong
worker, không chỉ giữa các chặng. Lượt corpus không giữ cutoff lịch05:10
ngày30/11 từ thử nghiệm cũ; một lượt dài không được tự dừng theo ngày cũ.

Mỗi chặng có cap local10M nhưng KHÔNG thay giới hạn ledger chung10M. Tất
cả chặng dùng cùng ledger, không tạo ngân sách mới khi chuyển chặng. Khi
hết ngân sách thì driver dừng, không tự reset/nâng limit. Còn5.545.582 token
tại thời điểm chuẩn bị scope. Theo mức3.545 token/case của560 lượt mới,
278.463 case tương đương gần987M token nếu đều được gọi; đây chỉ ngoại suy
vì một phần sẽ bị chặn và hồ sơ dài có thể khác. Chưa có ngân sách cho
toàn corpus, nên không cam kết hoàn thành279.464 với10M.

Chỉ chuẩn bị scope ID và kiểm thử offline, chưa chuẩn bị chặng thật đầu
tiên hoặc gọi model cho driver corpus, chưa upload gì thêm. Dữ liệu các
lượt cũ và bản sao lưu Hugging Face giữ nguyên.

## Ngân sách tổng60M và resume phần còn lại — 30/11/2026

Người dùng duyệt nâng ngân sách tổng lên60M token và xác nhận chỉ xử lý
PHẦN CÒN LẠI của corpus279.464, bỏ qua hồ sơ đã có response. Không phải gửi
lại toàn corpus, không cộng thêm60M vào hạn mức cũ và không reset usage.

Đã thêm action explicit `set-budget --total-token-limit 60000000`: giữ lock
driver và lock chung, backup SQLite trước khi cập nhật settings trong một
transaction, thêm audit budget_changes, đối chiếu fingerprint tất cả rows
requests trước/sau. Lặp lại cùng total là idempotent, không tạo top-up.
prepare/plan/status/run không tự nâng hạn mức. Các chặng vẫn có cap local10M
như cấu hình đã pin, nhưng dùng chung trần tích lũy60M, không reset khi sang
chặng. Nếu có worker active, cập nhật ngân sách bị từ chối.

Đã áp dụng local sau duyệt: limit10.000.000 ->60.000.000; accounted giữ
9.986.849, còn50.013.151. Giữ2528 request succeeded và18 uncertain nguyên
trạng. Backup tại
`data/backups/token-ledger/before-60000000-20261130T050247149391Z.sqlite3`;
receipt `data/receipts/token-budget-20261130T050247149391Z.json`.
Driver/chặng4 chuyển ready_to_resume, không chạy generation.

Resume nay thử khôi phục offline cho requesting/uncertain từ cache đã ghi
đủ hoặc raw JSON/SSE đầy đủ. Xác nhận request ID/model, token usage và kết
thúc transport; stream thiếu DONE hoặc usage không hợp lệ không được coi
là response hoàn chỉnh. Nếu cache/response đầy đủ đã lưu trước khi settle
hoặc checkpoint, ledger được reconcile về usage đã xác nhận, có audit và
hash bằng chứng; không gọi POST. Khoản giữ không có bằng chứng vẫn nguyên.
Không ghi đè output/validation cũ khi tái dựng; dùng recovered-output,
recovered-validation, recovered-metadata và recovery.json để truy vết.

Nếu gặp request ID đã có ledger hoặc folder mồ côi trước checkpoint, worker
khôi phục kết quả hoặc quarantine, không gửi lại và không chặn toàn lượt
chỉ vì request đó. JSON/schema/validation không đạt vẫn là response đã
nhận, tiếp tục bị loại khỏi danh sách gửi mới. Những hồ sơ thất bại/bất định
cũ giữ riêng cho xử lý sau, không tự retry và không tự xóa để chạy lại.

Khi provider trả lỗi quota rõ ràng (ví dụ insufficient_quota), payment402
hoặc xác thực401/403, chờ nhóm hiện tại xong rồi dừng gửi mới với trạng thái
riêng. Rate-limit429 thông thường vẫn theo Retry-After/backoff; không biến
thành retry cùng POST. Chưa có API đọc số dư xai247 được xác minh, nên60M
là trần local theo usage/reservation, không phải đồng bộ số dư dashboard.

Luồng giữ tối đa5 request cùng lúc, chờ cả nhóm kết thúc rồi nghỉ2 giây,
chuẩn bị từng chặng500 ID mới và tiếp tục chặng dang dở. Dừng khi hết ready
scope, hết hạn mức tích lũy60M, provider báo quota/payment/auth hoặc operator
yêu cầu. Input bị chặn vẫn cần xử lý riêng; không coi toàn bộ đã có response
khi còn input-blocked.

```bash
# Hạn mức60M đã được áp dụng, xem trạng thái:
bash .worktrees/office-khang/scripts/run-request-corpus.sh plan

# Tiếp tục chặng4, không cần chuẩn bị lại hay chép response:
bash .worktrees/office-khang/scripts/run-request-corpus.sh run

# Terminal khác:
bash .worktrees/office-khang/scripts/run-request-corpus.sh status
```

457 unit tests offline đạt: tăng cap không mất lịch sử/hold, backup/idempotency,
chặn khi active lock, recovery trước checkpoint/settlement, cache/raw JSON/SSE,
metadata hỏng, orphan response, không retry stream thiếu DONE, và provider
quota dừng sau nhóm hiện tại. Đã dry-plan kiểm tra chặng4 còn81 input ready
chưa gửi. Chưa gọi API trả phí trong lần sửa này.

## Tiếp tục sau operator_stop, tăng concurrency lên15 — 30/11/2026

Người dùng yêu cầu kiểm tra điểm dừng, chạy tiếp thật và tăng từ5 lên15
request đồng thời; vẫn chờ cả nhóm kết thúc rồi nghỉ2 giây. Đây là quyền
khởi chạy generation trong phần ngân sách tổng60M còn lại, không nâng cap.

Trước khi tiếp tục: driver và worker đều inactive, status operator_stopped.
Chặng10 có175/415 ready case đã nhận response, nhóm35 đã hoàn tất, không
có requesting. Case hoàn tất cuối theo timestamp là cbba:497104 lúc
18:42:44 UTC+7 ngày30/11; case kế tiếp cbba:497616, còn240 ready case trong
chặng10. Tổng history4.785 ID duy nhất. Ledger đã dùng/giữ18.491.118,
còn41.508.882 trên tổng60M. Không khôi phục/gửi lại175 case đã hoàn tất.

Thêm `set-concurrency --wave-size15`: giữ driver/shared/worker locks, backup
state và summary, chỉ thay cấu hình concurrency; đối chiếu fingerprint rows
để bảo đảm các kết quả cũ không đổi. Audit configuration_changes ghi nhóm
cũ và thời điểm thay đổi, các nhóm mới ghi max_parallel_requests riêng.
Không sửa các nhóm lịch sử từ5 thành15. Khi không truyền --wave-size, driver
dùng cấu hình đã lưu, nên cùng lệnh run tiếp tục dùng15 qua mọi chặng.

Đã áp dụng sau461 unit tests offline đạt (gồm15 worker đồng thời, barrier
giữa nhóm, migration không mất response, idempotency và active-lock guard).
Backup trước migration:
`data/backups/concurrency/20261130T124310525063Z/`.

Đã khởi chạy corpus driver trong managed foreground exec, không dùng nohup:
`bash .worktrees/office-khang/scripts/run-request-corpus.sh run`, log được
tee vào `data/runs/request-corpus-v001/worker.log`. Metadata phiên ở
managed-session.json; tool session ID không phải host PID. Xác nhận driver
lock đang giữ, summary chuyển running, nhóm36 có15 case và raw stream được
ghi cho cả15 request. Đã quan sát nhiều response mới hoàn tất trong nhóm36;
đây là bằng chứng request thật, không chỉ thông báo launch.

```bash
# Chỉ xem, không mở thêm worker trong lúc driver_active=true:
bash .worktrees/office-khang/scripts/run-request-corpus.sh status

# Sau khi dừng, cùng lệnh dùng để resume với concurrency đã lưu:
bash .worktrees/office-khang/scripts/run-request-corpus.sh run

# Chỉ thay concurrency khi mọi worker đã dừng:
bash .worktrees/office-khang/scripts/run-request-corpus.sh set-concurrency --wave-size 15
```

Không kết luận tăng15 là tối ưu hay dịch vụ sẽ ổn định lâu dài từ nhóm đầu.
Tiếp tục lưu thời gian/lỗi/usage để so sánh với nhóm5; giữ bảo vệ ngân sách,
Retry-After và dừng khi provider báo quota/auth. Các bước này không upload
thêm hoặc thay đổi dữ liệu đã sao lưu trên Hugging Face.

## Troubleshooting OperationalError khi worker vẫn active

Người dùng báo `Corpus driver stopped: OperationalError` nhưng thông báo cũ
chỉ có tên lớp, không có mã SQLite hoặc vị trí lỗi. Không đủ để kết luận
database locked, database hỏng hoặc hết dung lượng. Kiểm tra thực tế thấy
managed worker vẫn giữ driver/shared/worker locks; checkpoint chặng10 tăng
từ353 lên364 trong lúc đọc, sau đó hoàn tất và chuyển chặng11. Không mở
thêm worker, không restart worker đang hoạt động chỉ dựa vào thông báo từ
một invocation khác. Không tái hiện được chính lỗi cũ trong lượt chẩn đoán.

SQLite quick_check trả ok, journal_mode=delete; ổ đĩa còn khoảng9,9GB theo
byte và còn hơn5 triệu inode, quyền ghi file/thư mục ledger hiện có. Không
đổi journal mode/WAL, không xóa DB/journal/lock, không thay ngân sách.

Code có một điểm cần khắc phục: context manager của sqlite3.Connection
commit/rollback nhưng không tự close. Ledger cũ không đóng kết nối một
cách xác định. Đã đổi TokenLedger.connect thành context manager đóng trong
finally, thêm RLock cho các transaction trên cùng instance giữa các worker.
Model/network nằm ngoài lock, vẫn giữ15 request đồng thời. Read-only ledger
snapshot cũng được close xác định và dùng autocommit. Đây là cải thiện
quản lý kết nối/giảm tranh chấp, chưa phải bằng chứng nguyên nhân lỗi cũ.
Worker đang chạy đã import code cũ; thay đổi có hiệu lực ở lần khởi động
tiếp theo, không cố hot-reload hoặc gián đoạn request đang hoạt động.

Thêm action chẩn đoán không gọi model:

```bash
bash .worktrees/office-khang/scripts/run-request-corpus.sh diagnose
bash .worktrees/office-khang/scripts/run-request-corpus.sh status
```

Kết quả gồm active locks, checkpoint, disk/inode, quyền ghi, quick_check,
journal mode và cap/accounted tokens; lưu tại diagnostics/diagnose-<UTC>.json.
Ví dụ lượt kiểm tra này:
`data/runs/request-corpus-v001/diagnostics/diagnose-20261130T125845745164Z.json`.
Không ghi token xác thực, nguyên văn SQL, exception message tùy ý, locals
hoặc nội dung hồ sơ. Fatal error mới lưu sqlite_errorcode/sqlite_errorname,
nhóm lỗi (busy/locked/full/readonly/io/corrupt/cannot-open) và file/line/function
trong repo ở diagnostics/fatal-<UTC>.json. Worker error cũng giữ thông tin
an toàn trong metadata/summary để phân biệt lỗi local với lỗi model/API.

467 unit tests offline đạt, gồm connection close, rollback, lỗi SQLITE_BUSY
thực trên fixture, che dữ liệu riêng trong exception và diagnose read-only
không nạp credentials. Không tạo thêm paid worker trong lần troubleshooting.
Khi driver_active=false mới dùng lại run; nếu lỗi còn lặp thì đọc report mã
SQLite cụ thể trước, không lặp run vô hạn và không reset ledger để né lỗi.

### Tái hiện SQLITE_BUSY và khởi động lại có kiểm soát

Sau khi bổ sung logging, lệnh status thực sự tái hiện OperationalError với
sqlite_errorcode=5, sqlite_errorname=SQLITE_BUSY, tại ledger_snapshot khi đọc
settings. Driver vẫn active và checkpoint tiếp tục tăng. Báo cáo bằng chứng:
`diagnostics/fatal-20261130T125946905546Z.json`. Vì vậy đã xác định được lỗi
đọc SQLite bị tranh chấp trong lượt tái hiện, thay cho giả thuyết chung.

Bổ sung tối đa3 lần thử lại với chờ5 giây/lần và backoff0,2/0,4 giây cho
snapshot READ-ONLY, chỉ với SQLITE_BUSY/SQLITE_LOCKED (gồm extended codes).
Đóng connection trước backoff. Không retry lỗi readonly/full/cannot-open,
không thêm retry reserve/settle hoặc POST. Bộ transaction ledger vẫn đóng
xác định và tuần tự hóa ngắn trên cùng instance, giữ network ngoài lock.

Để nạp bản sửa, đã dùng maintenance stop marker yêu cầu dừng sau nhóm đang
chạy. Worker dừng an toàn ở chặng11,60 response,0 pending; giữ nguyên dữ liệu.
Backup DB/state/summary tại
`data/backups/sqlite-maintenance/20261130T130251381470Z/`; quick_check backup
ok. Marker thuộc maintenance đã được lưu trữ bằng rename, không xóa marker
của người dùng hoặc xóa DB/journal/lock. Không đổi journal mode hoặc cap60M.

Đã chạy lại managed foreground session với cùng lệnh run sau470 tests đạt.
Xác nhận driver_active=true, nhóm15 request, response tăng60->75 rồi77 và
tiếp tục. Chạy3 lệnh status đồng thời khi worker active đều exit0. Những
kiểm tra này chứng minh luồng thực tế hoạt động sau sửa, không bảo đảm lỗi
storage/lock từ tiến trình ngoài sẽ không bao giờ lặp lại. Nếu lặp, dùng
diagnose/report mã SQLite cụ thể thay vì chỉ xem tên OperationalError.
