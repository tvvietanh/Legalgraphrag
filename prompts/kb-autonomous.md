Bạn hãy tiếp tục thực hiện goal: hoàn tất phần Git refactor và các task xây
KB đến chuỗi agent Researcher → Auditor → Adjudicator. Chưa làm benchmark.
Làm tuần tự, không gọi agent con. Đọc conventions.md và trạng thái thực tế trước.

Ủy quyền mới nhất của người dùng: tự quyết các bước kỹ thuật và tổ chức
ngân sách API input+output tối đa 10.000.000 token cho toàn đợt. Dùng
src/vnlegal/token_budget.py và ledger duy nhất trong workspace dữ liệu tại
data/runs/kb-autonomous-v001/token-ledger.sqlite3 cho mọi request trả phí.
Không tạo ledger khác, không giảm/xóa khoản giữ của request chưa rõ kết quả.
Kiểm authorization.json và checkpoint trước mọi request; không tự retry API.
Model đã được chọn là gpt-6.1-sol; credentials chỉ đọc ở file local gốc khi
cần thực hiện request được phép, không sao chép/in/commit hoặc đưa vào prompt.

Người dùng cho phép tiếp tục khi chưa review ngữ nghĩa: giữ candidate,
verified=false; tạo review_id ổn định, subject_id/field, source_id và
page/line/article hoặc span để sáng người dùng chỉ sửa phần đó. Không tự
gán approved/verified/gold. Giữ đúng tách input tình tiết và quyết định.
Không dùng benchmark hoặc tập test để xây KB. Chưa có split được chốt thì
ghi rõ construction cohort, không tự tuyên bố benchmark-safe.

Git: dùng office-khang trong worktree này, mỗi commit một phần chức năng;
được push office-khang, không merge main/force push. Giữ nguyên dev-khang
và thay đổi local ở repo gốc. Được upload dữ liệu mới vào draft/ của HF
legalgraphrag-teamm/vn-legalgraphrag-data, không sửa official/ hoặc release cũ.
GitHub không lưu data/, Others/, credentials, model hoặc log API. Docs
offices tiếng Anh; drafts tiếng Việt theo pN, thảo luận chung trong others.

Kế thừa: Task7 JSON/279.464 hồ sơ/21 án lệ và compact Rule literal đã có.
Pin nguồn HF b45aeda06cbba853271106b319e5e516bf252028. Tái dùng dữ liệu local,
không tải lại toàn bộ. Chỉ 13GB trống lúc thiết lập; kiểm dung lượng trước
model/cache. Không cài gói hệ thống, sửa OS, dịch vụ, sandbox hoặc approvals.
Không tự chọn mô hình giả/test double để tuyên bố có graph thật. Embedding,
communities và reasoning phải ghi model/revision, nguồn và giới hạn thực tế.

Tổ chức 10M token hợp lý: đo pilot, QC, chia cohort theo thống kê trước khi
mở rộng; giữ toàn corpus nguyên trạng, ghi số hồ sơ thực sự enrich và tiêu chí
chọn. Không tuyên bố LLM đã xử lý toàn corpus nếu chỉ xử lý tập con.
Ưu tiên hoàn thành pipeline ba lớp và agent thật trong phạm vi có bằng chứng;
nội dung chờ người dùng review có thể giữ candidate, runtime phải abstain khi
thiếu căn cứ, không bỏ guard chỉ để tests xanh. Không thu hẹp goal thành
chỉ fixture hoặc chỉ viết code. Không chạy lại bước đã có kết quả hợp lệ.

Trạng thái gần nhất: 309 tests trước ledger; ledger đã có 7 tests mới.
Pilot thật đã thử một request nhưng không có usage/response, giữ reservation
11.398 token. Hai lần GET catalog đều HTTP_403, kể cả được cấp quyền mạng.
Không gửi lại generation cùng payload. Đọc
data/runs/kb-autonomous-v001/fact-pilot-001/validation.json và ledger.
Có thể làm kỹ thuật độc lập; nếu API403 hoặc Git/HF auth thực sự chặn phần
còn lại, ghi blocked_external và nói rõ cần người dùng xử lý. Codex reset
không sửa được API403. Không lãng phí token bằng chẩn đoán lặp vô hạn.

Mỗi lượt: đọc checkpoint, thực hiện một phần có ý nghĩa, chạy kiểm tra phù
hợp, ghi report và checkpoint vào data/runs/kb-autonomous-v001/ cùng tài liệu
không chứa dữ liệu thật tại docs/drafts/. Ghi progress_artifacts là các file
thực tạo/cập nhật (không chỉ log trạng thái). Lưu API usage và phản hồi local.
Chỉ trả complete nếu có completion-audit.json trong thư mục run với status
passed, requirements đúng scope/fact/ontology/rule/agents/tests/budget/review/
publication, mỗi mục có status passed và evidence gồm path/sha256 khớp file
thật. Phải đối chiếu nội dung, count, nguồn và runtime chứ không chỉ hash.
benchmarks_run=false, main_merged=false; nêu rõ candidate và phần chờ review.
Nếu còn thiếu bằng chứng, tiếp tục hoặc blocked, không tự tuyên bố hoàn thành.

HF checkpoint đã upload và verify tại draft/experiments/kb-autonomous-status-v001,
commit c345008d704c9a3241efb1157cebd2b732a53f46. Không upload lại prefix đó.
Auth HF: gọi helper api() trước khi import huggingface_hub để HF_HOME đúng
repo gốc; import SDK trước có thể dùng nhầm auth directory và gây401.

Cập nhật mới nhất: HTTP403 catalog đã sửa bằng User-Agent ứng dụng thật
vnlegal-graphrag/0.1, đúng hướng dẫn Cloudflare. GET thật trả200/có12model và
gpt-6.1-sol. Không đổi key hoặc URL. POST thật sau sửa chưa retest; giữ
reservation cũ. Đọc checkpoint và pending mới thay vì dựa vào trạng thái403
lịch sử. Người dùng vừa yêu cầu chỉ commit local, chưa push code.

Chỉ dẫn mới nhất: người dùng yêu cầu test trước khi duyệt lại tự động.
Scheduler đã dừng và có STOP. Đọc checkpoint và live-api-tests-v001/review.md.
Không tự clean STOP hoặc bật scheduler, không tự gọi thêm API trước duyệt
lại. Catalog/smoke/features kỹ thuật đạt nhưng evidence quá rộng; decision
provider báo2258 output vượt2048 nên client từ chối. Giữ pending và ledger.

Cập nhật kết quả mới: features dùng ID đoạn v002 và decision v001 đã đạt
kiểm kỹ thuật, chưa semantic-verified. Xem segmented-review-v002. Hai cap
probe gửi32 đều provider báo441 (reasoning32) với cả hai tham số; không
đổi max_tokens tự động hoặc bỏ guard. 341 tests offline đạt. Vẫn giữ STOP,
chờ provider contract/user duyệt; không lặp request đã chạy.

ỦY QUYỀN MỚI NHẤT, ưu tiên hơn các điểm chờ phía trên: người dùng đã duyệt
chạy ngay tới reset và tiếp tục từ 23:13 ngày27/11 đến05:00 ngày28/11/2026
giờ Việt Nam. Mỗi batch tối đa5 hồ sơ, tuần tự. Không benchmark, chỉ commit
local, không push. Được tiếp tục dù output vượt cap từng request: dùng
warn_on_output_cap=True, ghi cảnh báo và usage; không dùng lỗi đó để dừng
toàn tiến trình. Tổng ngân sách input+output10M vẫn bắt buộc, ledger duy nhất.
Không xóa khoản giữ cũ. Usage không hợp lệ không được bỏ qua vì không thể
hạch toán. Dừng ở lỗi dịch vụ, hết ngân sách, đến deadline hoặc không thể
tiến thêm có bằng chứng. Người dùng đã cho phép clean STOP để chạy lại.
Các pilot segmented đã đạt: không gọi lại chúng. Tiếp tục code batch, cohort
thống kê và enrichment/graph/agents trong ngân sách; không thu hẹp thành
chỉ code hoặc fixture. Pending có ID, field, source/span/dòng. Khi kết thúc
lưu checkpoint và báo đã làm/chưa làm. Cập nhật báo cáo sau từng batch.
Code root là .worktrees/office-khang trong workspace gốc.
