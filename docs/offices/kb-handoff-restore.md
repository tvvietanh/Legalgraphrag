# Khôi phục bản bàn giao KB

## Clone nhánh và cài local

```bash
git clone --branch office-khang --single-branch https://github.com/tvvietanh/Legalgraphrag.git
cd Legalgraphrag
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[data]' -r requirements-kb-local.txt -r requirements-embedding-local.txt
```

Các lệnh này dùng venv trong repo, không cài hệ thống. Với Windows nên chạy phần pipeline này trong môi trường Linux/WSL đã có; script semantic dùng `fcntl`. Hướng dẫn không tự cài WSL/dịch vụ hay thay cấu hình máy. Tài khoản HF của người nhận cần quyền đọc dataset private. Không nhận được quyền chỉ bằng có link, không gửi token vào chat hoặc commit.

```bash
HF_HOME="$PWD/.hf" .venv/bin/hf auth login
.venv/bin/python scripts/restore-kb-release.py --workspace .
.venv/bin/python scripts/restore-kb-release.py --workspace . --destination . --download
```

Lệnh đầu tiên của restore chỉ in kế hoạch; `--download` mới tải đúng revision trong `config/kb-handoff-release.json`. Đặt `.hf/` local được gitignore; tuyệt đối không đóng gói credentials. Cần khoảng5GB trống cho dữ liệu giải nén và cache tải; thêm khoảng0,6GB weights nếu chạy BGE. Không tải toàn279.464 hồ sơ.

Restore kiểm tra hash/size archive, hash inventory, từng thành viên tar; cấm traversal/link và không ghi đè file khác nội dung. Đường dẫn trong archive bắt đầu từ `data/...`. Nếu máy đã có dữ liệu xung đột, dùng `--destination data/restored/kb-handoff-v001` để giữ nguyên cả hai; khi chạy các bước sau dùng `--workspace data/restored/kb-handoff-v001`. Không xóa dữ liệu cũ để ép khớp. Archive/data không chứa API key.

## Kiểm chứng bằng dữ liệu thật

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python scripts/verify-kb-handoff.py --workspace .
```

Script thứ hai chạy40dev ×2 baseline, kiểm tra80 record,400 context spans với nguồn và so khớp metrics/ranking với kết quả TF-IDF đã đóng băng. Không sinh câu trả lời/gọi API. Output mặc định `data/runs/handoff-restored-dev40-v001`. Có thể chọn `--output data/runs/handoff-restored-dev40-v002` để tạo lần chạy riêng. Mọi benchmark pilot phải ghi rõ TF-IDF là lexical, chưa phải dense Vector RAG cuối cùng.

Đọc graph và đối chiếu đếm ở `data/kb/labor-a-candidate-kb-20261201-v002/report.json`; đối chiếu manifest và SHA inventory trước khi thay đổi. Dữ liệu raw/source/request/output được tra qua `cases.jsonl` → `refs` → `objects/` của từng snapshot; không dựa vào đường dẫn origin của máy cũ. Hai report revalidation nằm trong `audit/report.json` của snapshot5.401 và1.050.

## Tiếp tục BGE khi chủ dự án yêu cầu

Không có tiến trình nào tự khởi động sau restore. Script dưới là thao tác chủ động, chạy local CPU và chỉ tải model public khi gọi download:

```bash
.venv/bin/python scripts/restore-bge-model.py --workspace .
.venv/bin/python scripts/run-semantic-dev.py status --workspace .
.venv/bin/python -u scripts/run-semantic-dev.py run --workspace . > data/runs/semantic-resume.log 2>&1
```

Từ terminal khác:

```bash
tail -n 50 -F data/runs/semantic-resume.log
.venv/bin/python scripts/run-semantic-dev.py status --workspace .
.venv/bin/python scripts/run-semantic-dev.py stop --workspace .
```

Model public Xenova/bge-m3, commit `4de13258303883538bd53b696b452bf8099f0858`, ONNX INT8 CPU, CLS pooling, normalized. Model runtime revision `59c433472c01dd99b6bb3467e5016d1c74717aceeec95a52c788fca4d08a7309` là fingerprint cấu hình/assets, khác commit public. Runtime ORT1.20.1,4workers,4threads mỗi session,batch1; có nguy cơ tranh chấp CPU, cần đo máy mới trước khi điều chỉnh. Không cắt text đầu vào; batch query1. Cache theo texthash/modelrevision, tiếp tục không encode lại text đã có hợp lệ.

Script tiếp tục phần cache còn thiếu, dựng index rồi chạy80 retrieval dev; không gọi generation, không tự chạy200test. Mọi kết quả dense chỉ công bố sau `validation.json` hoàn chỉnh. Không xóa cache/đổi tokenizer, pool, revision để cố resume. Nếu cần đổi, tạo cache/index phiên bản mới và protocol mới. BGE retrieval không tự đổi Ontology lexical hiện tại thành semantic Ontology.

## Tái dựng corpus và KB ứng viên

Mặc định restore lấy cả artifacts đã dựng; không cần rebuild để test. Các script nhận output mới và không ghi đè snapshot:

```bash
.venv/bin/python scripts/build-common-corpus.py --workspace . \
  --snapshot data/kb/labor-a-pass-snapshot-20261201-v001 \
  --selection data/kb/labor-a-kb-selection-20261201-v001 \
  --policy data/kb/labor-a-mapping-policy-20261201-v002 \
  --laws data/kb/legal-article-contexts-20261201-v001 \
  --output data/kb/labor-a-common-corpus-rebuild-v001 \
  --deferred data/kb/labor-a-kb-deferred-rebuild-v001
.venv/bin/python scripts/build-candidate-kb.py --workspace . \
  --package data/kb/labor-a-common-corpus-rebuild-v001 \
  --benchmark data/benchmarks/vilegalexperts-200-v001/prepared-v002 \
  --output data/kb/labor-a-candidate-kb-rebuild-v001
```

Đây là tái dựng cùng652, không tự nhập5.797 hồ sơ pending. Khi mở rộng phải bổ sung quy trình metadata/warnings/mapping cho snapshot1.050, rà soát, lập selection mới và giữ hai ID loại; xem file next-steps. Đổi active pointer chỉ sau khi kiểm tra và được chủ dự án chấp thuận dữ liệu mới. README/receipt lịch sử chứa wrapper đường dẫn máy cũ không phải lệnh portable để copy.
