# Chuẩn bị so sánh RAG và ba Agents

## Phạm vi đã triển khai

CLI `scripts/rag-benchmark.py`, wrapper `scripts/run-rag-benchmark.sh`, package
`src/vnlegal/rag/` chuẩn bị corpus, chỉ mục, benchmark, thực nghiệm và báo cáo.
Dùng từ gốc repository chính, với code trong `.worktrees/office-khang/`.
Không có key hay dữ liệu thật trong code/Git. Các dữ liệu dưới `data/` là local.

Bảy cấu hình: `vector`, `naive-graph`, `project-graph`, `graph-agent1`,
`graph-agent2`, `graph-agent3`, `legalgraphrag`. Cấu hình project-graph không
Agent là đối chứng bổ sung để tách đóng góp của graph và Agents.

- Vector: TF-IDF chuẩn hóa cosine để kiểm tra offline; dense adapter dùng
  model Ollama đã có và digest cố định. Chưa có dịch vụ embedding local hoạt động.
- Naive graph: chung vector seed, mở rộng một bước có giới hạn qua nguồn/thực
  thể. `naive-graph.json` xuất rõ Source/Chunk/Entity và HAS_CHUNK/MENTIONS.
- Agent 1 gọi Researcher hiện có; Agent 2 gọi Auditor; Agent 3 dùng bộ kiểm tra
  Auditor không LLM trước Adjudicator. Full dùng cả ba vai trò.
- Có bộ sinh QA chung sau các bước được bật. Adjudicator hiện hướng về dự đoán
  điều luật/tội danh; kết quả của nó được giữ trong trace rồi chuyển sang QA.
  Đây là bản chuyển đổi sang bài QA, không phải điểm LJP chính thức.

## Bộ 200 câu thật

Nguồn: [ViLegalExperts](https://huggingface.co/datasets/DatNguyenAIML/ViLegalExperts),
commit `0bb255d8016b3bb8829d5b4b55e8719fd847e034`. Cần trích dẫn
[bài báo của tác giả](https://arxiv.org/abs/2609.39189). README nguồn không công bố
license dữ liệu rõ ràng; chưa tái phân phối dataset ra ngoài.

Kiểm kê 17.821 bản ghi QA test; giữ 245 câu duy nhất thuộc hình sự thực chất,
có nhãn nguồn ánh xạ được. Chọn cố định 200 test và 40 dev, seed 20261130,
loại trùng theo câu hỏi chuẩn hóa và URL tư vấn. Dev là tập cục bộ tách từ test
gốc; không quảng bá kết quả như điểm trên protocol chính thức của tác giả.

Trong 200 test: **137 câu có nhãn điều luật, 63 câu có nhãn mức văn bản**.
Chỉ số retrieval mang prefix `article_` hoặc `document_`, không gộp hai mức.
Đáp án là nhãn của nguồn, chưa được người trong dự án duyệt lại.

`content` trong context thực tế là tên file `context_<id>.json`. Các file hình
sự được thử tại commit cố định trả 404. Adapter không dùng tên file làm nội
dung: dùng `laws/legal_units.json` của compact release local để ánh xạ theo
số hiệu và số điều; loại nhãn ngoài kho hoặc không ánh xạ được. Câu không có số
điều chỉ được đánh giá mức văn bản. Không tự gán ngày hành vi hoặc phiên bản
luật đã kiểm chứng. Phiên bản/effective date cần được rà soát trước nghiệm thu.

Corpus thử: **844 đơn vị điều luật, 1.019 chunk**, từ bốn văn bản luật local;
không chứa câu hỏi hay đáp án. Đây là corpus hình sự giới hạn, không phải toàn
corpus của ViLegalExperts và chưa phải KB gồm toàn bộ bản án đang trích xuất.
Các artifact `prepared/` và `rag-vilegalexperts-200-v001/` ban đầu đã có marker
INVALID-CONTENT-REFERENCES; chỉ sử dụng `prepared-v002/` và corpus v002 bên dưới.

## Lệnh chuẩn bị và kiểm tra

```bash
bash .worktrees/office-khang/scripts/run-rag-benchmark.sh --help

# Các output đã có là immutable; dùng tên mới nếu muốn dựng lại.
bash .worktrees/office-khang/scripts/run-rag-benchmark.sh prepare-benchmark \
  --source data/benchmarks/vilegalexperts-200-v001/source \
  --output data/benchmarks/vilegalexperts-200-v003/prepared \
  --download --count 200 --dev-count 40 \
  --legal-units data/normalized/task-07-compact-v002/laws/legal_units.json

bash .worktrees/office-khang/scripts/run-rag-benchmark.sh plan \
  --corpus data/kb/rag-vilegalexperts-200-v002/corpus \
  --index data/kb/rag-vilegalexperts-200-v002/tfidf-index-v002 \
  --benchmark data/benchmarks/vilegalexperts-200-v001/prepared-v002
```

Đã chạy retrieval trên cả 200 câu, với 7 cấu hình được kiểm kê. Hai baseline
đo được; năm cấu hình project graph được ghi `blocked` vì chưa cung cấp graph
đủ điều kiện. Không có request LLM trả phí trong lượt benchmark này.

Kết quả: `data/runs/rag-benchmark-200-retrieval-v001/report.json` và
`results/<experiment-question-variant-hash>.json`. Recall@5 mức điều trên 137 câu:
TF-IDF vector 0,5474; naive graph 0,6277. Đây là kết quả chẩn đoán lexical,
chưa kết luận GraphRAG tốt hơn từ bộ số liệu này.

Chạy tiếp hoặc dựng lượt mới:

```bash
bash .worktrees/office-khang/scripts/run-rag-benchmark.sh run \
  --corpus data/kb/rag-vilegalexperts-200-v002/corpus \
  --index data/kb/rag-vilegalexperts-200-v002/tfidf-index-v002 \
  --benchmark data/benchmarks/vilegalexperts-200-v001/prepared-v002 \
  --output data/runs/rag-benchmark-200-retrieval-v001
```

Kết quả đã tồn tại, kể cả lỗi/không chắc chắn, không tự gửi lại. Thay model,
prompt, graph, snapshot, top-k hoặc context phải tạo output khác. Mỗi lần gọi
LLM được lưu cache và usage; cache hoàn chỉnh có thể được đọc lại mà không POST.

## Khi có dữ liệu và graph sẵn sàng

1. Chuẩn hóa documents JSONL với source_id, text, kind, verified và split.
   Hồ sơ cần case_id/matter_group_id. Tách held-out trước khi dựng graph,
   embeddings hay summary; không đưa nhãn của câu hỏi test vào KB.
   Với response extraction đã nhận, có lệnh nối nguồn sẵn:

   ```bash
   bash .worktrees/office-khang/scripts/run-rag-benchmark.sh prepare-extractions \
     --source-workspace data/distributed/extraction-halves-20261130-v001/labor-a \
     --run data/runs/request-corpus-v001-job-00002 \
     --matter-groups data/splits/matter-groups.json \
     --split-manifest data/splits/exclusions.json \
     --output data/kb/extraction-evidence-v001
   ```

   Lặp `--run` cho các job khác. Hai file split/group phải do dự án chuẩn bị,
   không tự coi mỗi case_id là một vụ việc độc lập. Lệnh này kiểm tra lại source
   và chất lượng, xuất documents, corpus, features và candidate-graph có actor,
   event, feature cùng evidence span. Mọi node/edge giữ verified=false;
   candidate-graph không tự thay thế Fact/Rule/Ontology đã duyệt.
2. `prepare-corpus --documents ... --split-manifest ... --output ...` tạo
   snapshot nguồn có hash và chunk span. Có thể nhập compact release với
   `--compact-release`, `--case-list`, `--matter-groups`.
3. Dùng các builder Fact/Rule/Ontology hiện có để tạo graph. Không chuyển cờ
   verified/production_ready chỉ vì extraction technical_pass.
4. `bind-project-graph --graph ... --corpus ... --source-map ... --output ...`
   nối nguồn graph với corpus; kiểm tra nguyên văn span/hash, giữ nguyên cờ
   review. Map JSON có dạng `{ "source-id-trong-graph": "source-id-trong-corpus" }`.
5. `build-index --corpus ... --output ... --embedding-model bge-m3
   --embedding-revision sha256:<digest-thực>` dựng dense KB khi dịch vụ local
   đã sẵn có. Không tự tải model hoặc khởi động dịch vụ hệ thống.
6. Chạy plan với `--project-graph` và cùng embedding model/revision; sửa dữ liệu
   hoặc review thật nếu báo blocked, không bỏ qua gate. Tune trên dev trước.
7. Chạy generate với profile model, key local và token ledger phân công rõ ràng.

Ví dụ generation sau khi đã chọn snapshot và ngân sách:

```bash
bash .worktrees/office-khang/scripts/run-rag-benchmark.sh run \
  --corpus data/kb/rag-vilegalexperts-200-v002/corpus \
  --index data/kb/rag-vilegalexperts-200-v002/tfidf-index-v002 \
  --benchmark data/benchmarks/vilegalexperts-200-v001/prepared-v002 \
  --variants vector naive-graph --mode generate \
  --remote-model-config .worktrees/office-khang/config/rag-benchmark-model.json \
  --credentials-file Others/config/xai247.credentials.local.json --allow-paid-api \
  --shared-ledger data/distributed/extraction-halves-20261130-v001/labor-a/data/runs/kb-autonomous-v001/token-ledger.sqlite3 \
  --shared-token-limit 30000000 --pilot-token-limit 2000000 \
  --output data/runs/rag-benchmark-200-generation-v001
```

Ví dụ trên tính vào 30M của laborA, không tạo thêm ngân sách ngoài hai gói.
Chưa thực thi lệnh generation này. Không khởi động thêm benchmark generation
nếu muốn giữ đúng 15 request đồng thời cho extraction; có thể tạm dừng extraction
sau wave rồi thực hiện benchmark.

## Chỉ số và giới hạn

Recall@k, MRR, nDCG tính theo nhãn nguồn thực có. Token-F1/EM chỉ là chỉ số
khớp văn bản cho QA, không chứng minh đúng pháp lý. Kiểm ID trích dẫn khác với
kiểm phát biểu có được bằng chứng hỗ trợ; cần review con người cho phần sau.
Báo cáo luôn kèm số mẫu/status, latency, usage và số lần gọi; không gộp blocked
vào một điểm mô hình giả. Chưa quy đổi tiền khi không có giá provider xác nhận.

Graph Agents hiện yêu cầu nguồn/checklist/version được duyệt và ngày sự kiện
khi xét hiệu lực. Dataset QA không cung cấp ngày hành vi nên một số câu sẽ
abstain/unknown theo thiết kế; không suy ngày để ép hệ thống trả lời.
