# Kiểm tra response, graph thử và agents — 01/12/2026

Trạng thái: đã kiểm kỹ thuật và dựng Fact sandbox; phương pháp mở rộng bên
dưới là đề xuất, chưa nghiệm thu nội dung pháp lý. Không gọi API, tải model,
upload, commit hoặc thay snapshot active.

## Phạm vi và bằng chứng

Kiểm trực tiếp 14 thư mục `data/runs/request-corpus-v001-job-00001` đến
`00014` trong workspace gốc. Không cộng lịch sử kb-extraction-500, các probe
50/400/1000 hoặc snapshot HF 5.000 để tránh cộng trùng. Không khẳng định đây
là toàn bộ dữ liệu ở máy laborB hay remote. Driver hiện ghi operator_stopped.

Đã đọc 5.347 case ID khác nhau; 5.137 có output.json. Với mọi output, đọc lại
source-map, đối chiếu SHA256 TXT, rồi chạy `extraction_batch.quality()` của
worktree office-khang: schema, literal, tham chiếu actor/event/feature và
source spans. Kết quả không thay đổi so với summary hiện hành.

| Kết quả | Hồ sơ |
| --- | ---: |
| technical_pass | 2.915 |
| validation_failed | 2.222 |
| request_uncertain | 209 |
| parse_or_validation_error | 1 |
| Qua kỹ thuật, không có heuristic flag | 374 |
| Qua kỹ thuật, có flag cần xem xét | 2.541 |

Flag tính theo hồ sơ và có thể chồng nhau: unsupported_literal 2.170,
legal_role_unconfirmed 2.256, possible_omission 609, numeric_mismatch 554,
identity_ambiguity 116, possible_leakage 1. Flag là tín hiệu triage, không
chứng minh hồ sơ sai pháp lý. Không có flag cũng không chứng minh đúng.

Response hiện có case_id, actors, events, bốn nhóm features, unknowns và
warnings. Chúng chưa cung cấp một bộ nhãn kết tội, mapping đúng bị cáo–Điều
luật phiên bản, temporal applicability hay checklist đã duyệt. Không suy
những trường này từ role=accused, action_text hoặc intent_remorse.

## Đầu ra đã dựng

Từ workspace gốc, mở `data/runs/graph-readiness-v001/audit.json` trước.

| File | Ý nghĩa |
| --- | --- |
| audit.json | Tổng hợp số lượng, hash summary và graph, coverage và giới hạn |
| inventory.json | Từng case, artifact path, trạng thái kiểm lại và hash; không sửa response |
| clean-case-ids.json | 374 case qua kỹ thuật và không có flag |
| fact-candidate.json | Fact sandbox: Case → ActorCandidate/EventCandidate/FeatureCandidate |
| features-candidate.jsonl | Bốn nhóm feature cho từng case, chưa embedding |
| agent-probe.json | Trace ba agents, query giả lập, không model/API |
| audit.py | Script thí nghiệm offline đã dùng; từ chối ghi đè đầu ra |

Fact sandbox có 6.832 node: 374 Case, 1.795 ActorCandidate,
2.805 EventCandidate, 1.858 FeatureCandidate; 13.056 cạnh có provenance.
Các quan hệ là CASE_HAS_ACTOR_CANDIDATE, CASE_HAS_EVENT_CANDIDATE,
PARTICIPATED_IN_CANDIDATE_EVENT, HAS_FEATURE_CANDIDATE và
SUPPORTS_FEATURE_CANDIDATE. Giữ evidence quote, offset, source ID và SHA256.
Actor ID chỉ có nghĩa trong case; không hợp nhất người theo tên.

Mọi node/cạnh verified=false; Case split=sandbox, graph_eligible=false.
Không bịa matter_group_id hoặc chia graph/test khi chưa có grouping thật.
Đây là graph xem cấu trúc và nguồn, chưa phải snapshot cho benchmark/runtime.
Không đổi flags để đưa sandbox qua production gates. 374 case cũng chưa
được kiểm domain phù hợp nhóm tội mục tiêu.

Bốn nhóm features có nội dung ở: defendant_info 157/374, criminal_acts
361/374, victim_property_details 232/374, intent_remorse 276/374.
Không tự điền nhóm trống. Các case thiếu criminal_acts cần triage trước
đánh giá ontology theo hành vi hình sự.

Rule graph tái sử dụng từ `data/manifests/task11-rule-candidate-active.json`:
đã đối chiếu hash, load và validate graph, không rebuild/copy. Có 4 LawDocument,
844 LawArticleVersion, 2.731 LawClauseVersion, 5.773 LawPointVersion,
21 GuidanceDocument, tổng 9.373 node/9.348 cạnh; verified_nodes=0.
Chỉ có HAS_ARTICLE/HAS_CLAUSE/HAS_POINT: 21 guidance chưa có cạnh GUIDES;
không có DiagnosticChecklist. Đây là lớp literal, chưa phải Rule đầy đủ.

## Phương pháp đề xuất cho từng lớp

### Fact

1. Dùng actor/event/features sandbox hiện có để kiểm cấu trúc và truy nguồn.
2. Review mẫu phân tầng: một/nhiều bị cáo, vai trò mơ hồ, số tiền, lời khai,
   quyết định tố tụng và khác biệt giữa lời cáo buộc với nhận định của tòa.
3. Thêm nhánh trích riêng từ phần quyết định để lấy bị cáo, tội danh và
   citation nguyên văn; nhánh này không làm đầu vào feature/query heldout.
4. Resolver ánh xạ citation sang article_version_id có nguồn, khoản/điểm,
   mốc thời gian và trạng thái unresolved. Chỉ thêm DEFENDANT_CONVICTED_AS,
   DEFENDANT_APPLIED_ARTICLE khi bằng chứng xác nhận đúng quan hệ.
5. Gom matter/near-duplicate, chốt exclusions rồi mới chuyển phần đã review
   sang đầu vào builder production. Mở rộng dần 374 → phần đủ điều kiện
   trong 2.541 case có flag, không chấp nhận tự động cả batch.

### Ontology

Giữ hai cách nhìn rõ ràng: thiết kế overall gọi ontology là khái niệm và
checklist; builder hiện hành chủ yếu tạo bốn nhóm feature, similarity và
community. Cần adapter gắn feature với condition/concept được duyệt;
không coi việc đã có kNN là đã có ontology pháp lý đầy đủ.

Chuyển feature item thành text theo thứ tự bốn nhóm cố định; giữ liên kết
item → event → đoạn nguồn. Pin BGE-M3/revision/dimension, cache theo
feature hash + model revision. Không dùng vector giả hoặc trộn model.
Khởi đầu k=3, so sánh k=5/10 và lọc similarity qua review cặp gần/khó;
dùng ANN/blocking khi mở rộng thay vì all-pairs Python cho toàn 279.464 case.
Builder hiện dùng cosine brute force và Louvain trên Fact+similarity graph;
nếu đổi Leiden hay chỉ dùng similarity cần ghi thành biến thể riêng.

Chốt matter/split trước embed, community và summary. Review hàng xóm về
yếu tố pháp lý, không chỉ từ giống nhau; case nhiều vai trò phải giữ actor
scope. Summary cần nguồn và lineage mọi member. Thiếu model local/pinned
và quyền dùng API mới thì giữ feature rows, chưa dựng vector/community.

### Rule

Tái dùng literal hierarchy hiện có, ghép own_text cha/con khi truy hồi,
không lặp toàn văn ở từng node. Bổ sung evidence resolver chuẩn runtime:
source_id, text_sha256, start/end/quote; mapping ID law document/version.
Effective dates, văn bản sửa đổi và điều khoản chuyển tiếp cần nguồn riêng,
không dùng tên văn bản hoặc LLM để tự kết luận hiệu lực.

Bắt đầu checklist candidate từ vài Điều thuộc nhóm tội mục tiêu; mỗi
condition có evidence, AND/OR, ngoại lệ và unknown policy. Review trước
khi approved. Chỉ tạo GUIDES/AMENDS/SUPERSEDES/ARTICLE_DEFINES_CHARGE khi
nguồn xác nhận. 21 node guidance không tự tạo thành 21 quan hệ áp dụng.

### Tích hợp và bổ sung sau

Dùng GraphSnapshot và namespace ID chung. Giữ ba lớp logic và manifest
riêng; hợp nhất khi schema/provenance tương thích. Snapshot bất biến v001,
v002; manifest ghi nguồn/hash, extractor/prompt/model, law revision,
review status, grouping/split, embedding và input hashes. Khi bổ sung
case chỉ tính lại phần liên quan; community/summary phải dựng lại nếu
membership đổi. Không gộp thiếu liên kết thành graph production có vẻ đủ.

## Kiểm tra agents

Đã đọc Researcher → Auditor → Adjudicator và chạy 110 tests của Fact,
Ontology, Rule, compact Rule, merge, contracts, ba vai trò, pipeline và
integration safety. Lệnh từ worktree office-khang:

```bash
PYTHONPATH=src:tests ../../.venv/bin/python -m unittest \
  test_fact_graph test_ontology_graph test_rule_graph test_compact_rule_graph \
  test_kb_snapshot test_agent_contracts test_researcher test_auditor \
  test_adjudicator test_agent_pipeline test_agent_integration_safety
```

Kết quả: 110 tests pass, fixture tổng hợp/mock, không chứng minh LLM thật
hoặc độ chính xác pháp lý. Lượt đầu gọi tests.test_agent_pipeline thiếu
tests trong PYTHONPATH nên lỗi import test_adjudicator; sửa cách gọi như
trên, không sửa code để né lỗi.

Probe trực tiếp với Fact sandbox và tình tiết tổng hợp, model=None,
embedding=None trả insufficient_evidence. Đây là kiểm gate candidate,
chưa kiểm chất lượng semantic retrieval hoặc suy luận pháp lý.

Các chỗ cần nối tiếp:

- Researcher hiện duyệt Case → CASE_HAS_DEFENDANT → Defendant → luật;
  ActorCandidate/EventCandidate không thay thế đường đi này. Mặc định
  verified-only nên sandbox hiện không được trả làm bằng chứng xác minh.
- Ontology cần embedding provider pin cùng model/revision với query;
  corpus features không tự tạo backend cho Researcher.
- Auditor cần law evidence chuẩn, checklist đã approved, phiên bản/hiệu lực
  và event_date. Lớp Rule literal hiện chưa đáp ứng hợp đồng đó.
- Adjudicator cần audited evidence đủ nguồn; thiếu thì abstain là kết quả
  phù hợp. Không đổi verified hoặc bỏ gates để tạo một câu trả lời.
- excluded_case_ids phải bao phủ cùng matter từ upstream; agents không
  tự chứng minh split sạch. Chưa có data/splits trong workspace gốc.

Thứ tự tiếp theo: grouping/domain và review mẫu → nối citation/phiên bản
và vài checklist có nguồn → embedding/ontology → merge có manifest →
smoke truy hồi không LLM → E2E với mô hình thật trong ngân sách được cấp.
Chưa có embedding/community/checklist mới hoặc E2E LLM trong lượt này.
