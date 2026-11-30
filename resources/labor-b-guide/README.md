# Bàn giao laborB: extraction, KB và benchmark

Repo: https://github.com/tvvietanh/Legalgraphrag — nhánh **office-khang** (dấu gạch ngang).
Dự án nghiên cứu LegalGraphRAG cho pháp luật hình sự Việt Nam. Ba vai trò hiện
có là Researcher, Auditor, Adjudicator. Code có kiểm thử; KB/nhãn pháp lý chưa
được coi là hoàn chỉnh hoặc đã được chuyên gia duyệt.

## 1. Chọn một workspace duy nhất

```bash
git clone --branch office-khang --single-branch https://github.com/tvvietanh/Legalgraphrag.git Legalgraphrag-office-khang
cd Legalgraphrag-office-khang
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[data]'
export HF_HOME="$PWD/.hf"
.venv/bin/hf auth login
```

Tài khoản HF cần được cấp quyền đọc repo private
https://huggingface.co/datasets/legalgraphrag-teamm/vn-legalgraphrag-data.
Không ghi token vào README, code, prompt hoặc Git. Lệnh login lưu auth local.
Không có model được tự tải hoặc dịch vụ hệ thống được tự khởi động.

Nếu nhận file `guide-for-laborB.zip` mà không clone Git: giải nén, dùng
`guide-for-laborB/office-khang/` làm workspace và chạy các lệnh ở trên từ bước
tạo venv. Zip có toàn bộ source code cần thiết. Không chạy đồng thời cả bản
clone và bản trong zip cho cùng một phân công.

Đọc `AGENTS.md`, `conventions.md`, README dự án, rồi thư mục hướng dẫn này.
Mọi lệnh dưới đây chạy từ root source code, không từ bên trong resources/.

## 2. Lấy dữ liệu đã đóng băng

```bash
bash resources/labor-b-guide/run.sh restore-kb
bash resources/labor-b-guide/run.sh kb plan
bash resources/labor-b-guide/run.sh benchmark plan
```

`restore-kb` tải khoảng 121 MB từ commit HF cố định trong `config/labor-b-data.json`.
Giải nén cần khoảng vài GB trống. Nội dung gồm 5.000 response duy nhất và nguồn,
source-map, output, validation, luật local, bộ 200 test/40 dev và chỉ mục lexical.
Mọi file được kiểm SHA256; giữ file giống hash, dừng khi gặp file đã sửa khác hash.

**5.000 response không đồng nghĩa 5.000 hồ sơ đạt chất lượng:** 2.838 technical_pass,
2.161 validation_failed, 1 parse_or_validation_error. Giữ toàn bộ để review;
stage graph chỉ nhận hồ sơ qua kiểm tra nguồn và kỹ thuật. Đây là KB input
snapshot, không phải graph hoàn chỉnh. Các response lấy theo thứ tự job đã dừng,
không phải mẫu ngẫu nhiên đại diện toàn corpus. Không gửi lại extraction cho 5.000
hồ sơ này. Snapshot không chứa API key, token HF hay ledger chi tiêu.

Dữ liệu khôi phục nằm trong `data/handoff/kb-5000-workspace/`. Không sửa snapshot;
mọi bản KB/index/benchmark phát sinh dùng thư mục phiên bản mới.

## 3. Chạy phần request của laborB, độc lập laborA

```bash
bash resources/labor-b-guide/run.sh restore-all
bash resources/labor-b-guide/run.sh worker-configure
bash resources/labor-b-guide/run.sh worker-run
```

`restore-all` lấy thêm archive worker khoảng 976 MB. Worker nằm tại
`data/workers/labor-b/`, chỉ có **136.558 mã hồ sơ của laborB**, không giao tập
laborA. Nhập API key bằng chế độ ẩn; URL đã pin, không cần gửi key cho coding agent.
Máy laborA đang chạy riêng; không tải/chạy gói laborA trên máy này.

Terminal thứ hai:

```bash
bash resources/labor-b-guide/run.sh worker-status
bash resources/labor-b-guide/run.sh worker-stop
```

Đợi driver_active=false sau stop; chạy tiếp bằng worker-run. Mỗi nhóm tối đa
15 request, đợi hết cả nhóm rồi nghỉ 2 giây. Lỗi chất lượng được ghi và tiếp tục;
quota/auth/storage hoặc hết ngân sách thì dừng. Không xóa ledger/checkpoint.
Outcome không chắc chắn không được tự POST lại. Response hoàn chỉnh local được
phục hồi khi có đủ bằng chứng; đổi key không đặt lại bộ đếm.

Ngân sách mới laborB là 30M token, độc lập ledger laborA 30M. Nếu dùng chung key,
hai máy vẫn cùng chịu số dư/rate limit provider. Chạy generation benchmark dùng
cùng ledger laborB, với sublimit 2M; không có thêm 2M ngoài 30M. Tạm dừng
extraction laborB và đợi hết wave trước khi bật benchmark generation nếu cần
giữ đúng mức đồng thời. Bộ 5.000 đã có response không tiêu lại token extraction.

## 4. Phần KB-building được giao

Đọc `kb-building/README.md`, `prompts/01-kb-builder.md` và source builders.
Giải quyết mapping matter_group_id và split trước khi tạo graph bản án. File
`data/handoff/matter-groups.pending.json` trong snapshot cố ý để null; không tự
đổi mỗi case_id thành một vụ việc đã xác minh. Có thể viết công cụ phát hiện
nhóm/near-duplicate và xuất review queue, nhưng không tự gán nhãn approved.

Chỉ khi có mapping/split phù hợp:

```bash
bash resources/labor-b-guide/run.sh kb stage \
  --matter-groups data/splits/matter-groups.reviewed.json \
  --split-manifest data/splits/exclusions.json \
  --output data/kb/labor-b-evidence-v001
```

Lệnh tạo corpus, graph actor/event/feature ứng viên và provenance. Fact/Rule/
Ontology builders hiện có dùng để hoàn thiện các tầng sau. Raw response chưa
đạt để riêng; không coi technical_pass là kiểm chứng đúng pháp lý.

## 5. Sáu cấu hình benchmark chính

| Mã CLI | Cấu hình |
| --- | --- |
| vector | Naive Vector RAG |
| naive-graph | Naive Graph RAG, seed + mở rộng nguồn/thực thể |
| graph-agent1 | Graph của dự án + Researcher |
| graph-agent2 | Graph của dự án + Auditor |
| graph-agent3 | Graph của dự án + Adjudicator |
| legalgraphrag | Graph + cả ba Agents |

Đây là sáu pipeline, dùng chung LLM để so sánh; không phải sáu bộ trọng số phải
huấn luyện. Cấu hình project-graph không Agent là đối chứng phụ tùy chọn, không
nằm trong sáu dòng báo cáo chính. Kế hoạch ở `config/labor-b-experiments.json`.

```bash
bash resources/labor-b-guide/run.sh benchmark retrieval
bash resources/labor-b-guide/run.sh benchmark report
bash resources/labor-b-guide/run.sh test
```

Lượt đầu mặc định dùng corpus 844 điều luật/1.019 chunk của snapshot để kiểm tra
pipeline: nó **chưa phải corpus kết hợp 5.000 bản án**. TF-IDF chỉ là pilot lexical,
không quảng bá thành BGE/dense baseline. Để dùng corpus case+law đã xây, truyền
`--corpus`, `--index`, `--project-graph` và output phiên bản mới cho wrapper.

Trong sáu cấu hình chính, hai baseline có thể chạy lexical ngay;
bốn cấu hình có Agents sẽ ghi blocked nếu thiếu graph đủ điều kiện. Không có
điểm Agent giả. Adjudicator hiện hướng LJP, QA cần kiểm tra độ phù hợp adapter,
đặc biệt ngày sự kiện và đầu vào audit; đọc `benchmark-building/README.md`.

200 test và 40 dev cố định từ ViLegalExperts; test có 137 nhãn mức điều và 63
nhãn mức văn bản, tính riêng. Không tune bằng đáp án test. Phiên bản luật local
và gold của nguồn chưa được duyệt ngữ nghĩa. Chỉ chạy generation khi đã xem plan:

```bash
bash resources/labor-b-guide/run.sh benchmark generate \
  --project-graph data/kb/labor-b-reviewed-v001/graph.json \
  --output data/runs/labor-b-six-models-generation-v002
```

Đường dẫn graph trên là output cần xây/review, không phải file có sẵn. Chọn
model/revision embedding rõ ràng; không giả lập digest hoặc cài package hệ thống.

## 6. Làm việc bằng coding agent và bàn giao lại

Copy nội dung `prompts/00-onboarding.md` vào coding agent trên máy laborB, sau
đó dùng lần lượt prompt KB và benchmark. Branch làm việc gợi ý:
`labor-b/kb-benchmark-v001`, bắt đầu từ office-khang. Không sửa main, không force
push. Code/tests/docs vào Git; dữ liệu, graph, log và credentials giữ ngoài Git.

Khi bàn giao: gửi commit/patch, test log, manifest/hash KB/index, split/grouper
report, report sáu pipeline với status/coverage/time/token và danh sách blockers.
Để gửi response mới: stop, đợi hết wave, chạy
`bash resources/labor-b-guide/run.sh worker-export-results`, gửi archive kết quả
và SHA256 về điều phối. Không gửi nguyên workspace đã configure vì có key local.
