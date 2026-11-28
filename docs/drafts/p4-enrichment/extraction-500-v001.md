# Chuẩn bị và trích xuất 500 hồ sơ

Báo cáo này giữ lịch sử chuẩn bị/lượt lỗi đầu. Kết quả sửa kết nối IPv4,
HTTP524, streaming và tiến độ mới nằm ở
[api-transport-stability-v001.md](api-transport-stability-v001.md).

## Phạm vi đã duyệt

Người dùng duyệt chuẩn bị 500 input, chạy tuần tự từng hồ sơ, 100 batch × 5.
Đợt này chỉ actors/events/features từ diễn biến; chưa chạy decision riêng,
critic, benchmark, xây graph chính thức hoặc sửa output bằng request bổ sung.
Dùng `gpt-6.1-sol` và ledger 10M hiện có, không reset. Chỉ commit local;
không push Git hoặc upload Hugging Face.

## Đã chuẩn bị

- Quét 279.464 record trong compact release đang active; 15.056 thiếu facts,
  11.703 ngoài giới hạn độ dài facts thô của lần chọn này.
- Chọn đúng 500 ID, cân theo 16 shard × 3 nhóm độ dài facts thô bằng seed/hash
  và vòng lần lượt. Không có metadata nhóm tội đủ tin cậy nên không tự tuyên
  bố cân bằng ngành/tội danh. Không coi mẫu này đại diện corpus/benchmark.
- 103 ứng viên bị loại khi kiểm tra nguồn, ranh giới hoặc kích thước; có log.
- 5.062 segment, tổng user prompt 3.479.931 byte UTF8; từng prompt từ 3.959
  đến 13.408 byte. Byte không phải token; usage thực tế nằm ở summary.
- Kiểm tra offline 500 input: hash nguồn/request/map, offset text và schema.
  Không xác nhận đã loại hết leakage hoặc đã đúng về nội dung pháp lý.

Lần chuẩn bị đầu có thiếu ứng viên và header trong facts. Lần tiếp theo
phát hiện lỗi vòng lặp vượt số lượng yêu cầu. Đã sửa, giữ các lần chuẩn bị
offline trong `data/archive/kb-extraction-500-preparation-attempt-01/` và
`...-02/`; chúng chưa gọi model. Chỉ thư mục run v001 hiện tại được dùng.

## Luồng code và phân loại

1. `prepare-extraction-500.py`: kiểm compact release, chọn ứng viên, đối chiếu
   source, gọi `narrative_region()` và `narrative_segments()`, soạn request.
2. `narrative_region()`: bỏ heading/mở đầu truy tố nhận diện được; dừng trước
   paragraph chứa cue cáo trạng/tranh luận/quyết định đầu tiên. Giữ phần bị
   bỏ và lý do. Có thể loại thừa hoặc bỏ sót do OCR; chưa bảo đảm sạch tuyệt đối.
3. `narrative_segments()`: nhóm câu/mệnh đề, không ngắt dấu số thập phân thông
   thường; giữ ID, paragraph, hàng xóm và vị trí gốc. Chặn mệnh đề quá dài.
4. `run-extraction-500.py`: kiểm hash, gọi adapter lưu raw, `BudgetedModel`
   giữ/settle usage vào ledger chung, parse JSON rồi gọi `quality()`.
5. `quality()`: schema/ID/nguyên văn; cờ số liệu, thiếu dữ kiện chọn lọc,
   lặp text chuẩn hóa, leakage và mơ hồ tên từ warning. Không phải kiểm đủ ngữ nghĩa.

Trạng thái cuối: `parse_failed`, `validation_failed`, `technical_pass` hoặc
`request_uncertain`. Pass có cờ nghi ngờ được tách khỏi pass không cờ;
tất cả `verified=false`. Ghi `error-batch.json`, không tự gọi lại. Cờ số liệu
có thể do đổi cách viết; cờ thiếu chỉ dò một số chuỗi tiền/khối lượng. Không
dùng số flag ít hơn làm bằng chứng đúng pháp lý hơn.

## Đọc kết quả

Workspace gốc: `data/runs/kb-extraction-500-v001/README.md`.

- `manifest.json`, `selection.jsonl`, `offline-validation.json`: mẫu/input.
- `inputs/cbba-<id>/prompt.txt`: user message; request.json là payload nội bộ.
  System message do `remote_model.py` thêm khi gửi.
- `source-map.json`, `segments.jsonl`, `excluded-segments.jsonl`: đối chiếu TXT gốc.
- `responses/cbba-<id>/raw-response.json`: HTTP envelope nếu nhận được;
  `raw-content.txt`: content; `output.json`: JSON parse được.
- `validation.json`: trạng thái/cờ/vị trí nguồn; `metadata.json`: usage/thời gian.
- `summary.json`, `checkpoint.json`, `error-batch.json`: tiến độ và nhóm lỗi.

Manifest là kết quả giai đoạn chuẩn bị, không phải trạng thái API hiện tại.
Đọc summary để biết thực tế đã gửi/nhận bao nhiêu.

## Rà soát bổ sung đầu vào

Đối chiếu output đầu phát hiện nhận định xử lý nằm trong vùng facts. Đã bổ
sung cue nhận định pháp lý và rà lại phần chưa gửi: 8 input được thu hẹp
ranh giới, 8 input bị chặn do không còn đủ diễn biến rõ ràng. Giữ nguyên
500 ID và input của batch đầu; không gửi lại hồ sơ đã thử. Bản trước sửa
nằm trong `data/archive/kb-extraction-500-input-refinement-01/`.

Input revision 2 hiện có 492 ready, 8 input_blocked; 5.045 segment, tổng
prompt 3.474.554 byte UTF8. Đã đối chiếu lại hash/offset toàn bộ 500 input.
`input-refinement.json` và `offline-validation.json` ghi chi tiết. Không coi
cue bổ sung là bằng chứng loại được mọi nhận định pháp lý.

## Kết quả thực chạy và điểm dừng

Runner dừng `stopped_requires_reconciliation` ở request thứ 2:

| Hồ sơ | Kết quả | Usage đã nhận |
| --- | --- | --- |
| cbba:70512 | technical_pass, còn cờ; chỉ candidate cần review | 6.305 token |
| cbba:1393488 | request_uncertain, lỗi giao tiếp URLError | Chưa nhận |

498 ID chưa gọi API, gồm 490 ready và 8 input_blocked. Chưa hoàn tất batch
đầu hoặc gate kiểm nguồn; chưa chạy các batch còn lại. Không tự gửi lại
request chưa rõ kết quả. Kiểm tra read-only `/models` thành công, có 12 model
và có model đã chọn; điều này không chứng minh endpoint sinh nội dung ổn
định. Không có mã HTTP hay nguyên nhân mạng cấp thấp được client cũ giữ lại
ở request lỗi, nên chưa kết luận là DNS/TLS/proxy/timeout hay lỗi máy chủ.
Client đã bổ sung giữ loại lỗi mạng cấp thấp cho các lần sau, không in URL/key.

Output đầu dùng 2.064 input + 4.241 completion token; completion đã gồm
1.418 reasoning token provider báo. Provider trả vượt cap yêu cầu 4.096;
đây là warning theo quyền đã duyệt, không phải nguyên nhân dừng. Thời gian
hai lượt lần lượt 394,997 và 268,262 giây. Timeout socket không bảo đảm một
deadline tổng cho toàn request.

Ledger chung sau dừng: accounted 213.500, còn 9.786.500/10M. Riêng đợt này
có 6.305 token đã biết và 14.631 token reservation giữ cho request chưa rõ;
reservation không phải usage/phí thực tế. Không reset hay xóa khoản giữ.

## Đối chiếu output đầu

Đã đọc nguồn và output; cập nhật nhãn bằng Python offline, không sửa raw
response/output. `validation-initial.json` giữ QC đầu, `validation.json` là
QC revision 2 có cờ nguồn/role và đường dẫn trường cụ thể.

- Các diễn biến chính và kết quả giám định được giữ; không suy đã sử dụng
  ma túy chỉ từ mục đích đến địa điểm để sử dụng.
- Còn một event về xử lý hành chính/nhận định từ nguồn; gắn possible_leakage.
- Một chủ thể khám xét được gán từ tổ bắt giữ dù câu nguồn chưa nói rõ.
- Vai trò tố tụng cần kiểm tra vì đoạn cấp cho model không gọi rõ bị cáo.
- Số trong nguồn có cách viết không nhất quán; một cờ thiếu do khác khoảng
  trắng, một số lượng chỉ có ở segment trước segment được dẫn. Không tự sửa số.

`first-batch-source-audit.json` ghi các nhận xét ở trường/segment, trạng thái
`incomplete_service_error`, không mở gate tiếp tục. Đây là assistant review,
không phải chuyên gia pháp lý hoặc gold benchmark. Output đầu vẫn cần
review trước graph; chưa có output được nghiệm thu để xây graph chính thức.

## Kiểm tra và vận hành

369 unit tests offline đạt; shell syntax và lệnh status đã chạy thực tế.
Không push Git, upload HF hoặc chạy benchmark. Xem trạng thái không gọi API:

```bash
bash .worktrees/office-khang/scripts/run-extraction-500.sh status
```

`first`/`continue` không tự vượt qua checkpoint lỗi. Cần đối chiếu request
chưa rõ và cho phép tiếp tục sau lỗi dịch vụ; không chạy lại prepare để tạo
đợt mới hoặc xóa ledger nhằm né khoản giữ/kiểm tra trùng.
