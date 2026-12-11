# Báo cáo Day 25: SRE cho dịch vụ LLM

**Họ tên:** Lê Thành Đạt · **MSSV:** 2A202603579

**Máy đo** Intel Core i7-10750H @ 2,60 GHz, 6 lõi vật lý, 12 luồng, Windows 10 build 19045, Python 3.13.11.

## Phần A: SLI, SLO và baseline

**A1.** SLI khả dụng là tỷ lệ request trả HTTP 200 trên tổng số request. SLI độ trễ là p95 TTFT của request thành công. TTFT đo từ lúc gateway nhận request tới token đầu tiên từ provider, gồm thời gian chờ slot, backoff và các lần gọi trước khi nhận token. TPOT đo thời gian trung bình giữa các token sau token đầu, tính từ khoảng cách giữa token đầu và token cuối chia cho số khoảng. TTFT phản ánh thời gian người dùng chờ bắt đầu, còn TPOT phản ánh tốc độ nội dung xuất hiện sau đó. Đọc thêm `good_rate` để thấy tỷ lệ trên toàn bộ request vừa thành công vừa có TTFT ≤ 800 ms. [Bộ tổng hợp SLI](../lab.py#L127)

**A2.** Em lọc các dòng HTTP 200 có `ttft_ms`, sắp tăng dần và lấy phần tử chỉ số `min(n − 1, floor(0,95 × n))`, đánh số từ 0. Lượt khởi đầu có 137 request thành công, chỉ số 130 và p95 tự tính 189,3 ms, khớp JSON. Lượt cuối có 137/137 request thành công, chỉ số 130 và p95 tự tính **273,6 ms**, khớp tệp tổng hợp. Tỷ lệ thành công **100,00%** và p95 đều đạt mục tiêu của lượt baseline. [Log khởi đầu](../results/before/baseline.requests.jsonl) · [Tổng hợp khởi đầu](../results/before/baseline.json) · [Log cuối](../results/baseline.requests.jsonl) · [Tổng hợp cuối](../results/baseline.json)

**A3.** SLO 99% cho phép 1% request lỗi trong 30 ngày. 30 ngày có 43.200 phút, nên ngân sách tương đương **432 phút** lỗi toàn phần nếu tốc độ request không đổi. Với 300 request/phút, cửa sổ có 12.960.000 request và ngân sách là **129.600 request lỗi**. Lượt baseline chỉ đại diện cho bài đo ngắn. [Cấu hình SLO](slo.json)

## Phần B: Resilience dưới chaos

**B1.** Mỗi ô là tỷ lệ thành công, p95 TTFT tính bằng ms và amplification (số lượt gọi provider trên mỗi request của khách). Dấu — biểu thị lượt đo không có HTTP 200 để tính p95.

| Thay đổi | `errors` | `outage` | `ratelimit` |
|---|---|---|---|
| Khởi đầu | 76,81% / 157,9 / 1,000× | 0,00% / — / 1,000× | 85,19% / 181,6 / 1,000× |
| Retry 503 | 100,00% / 216,0 / 1,290× | 0,00% / — / 3,000× | 85,19% / 173,5 / 1,000× |
| Thử retry 429 theo Retry-After | 100,00% / 220,1 / 1,290× | 0,00% / — / 3,000× | 91,36% / 1.175,2 / 1,309× |
| Fallback | 100,00% / 225,0 / 1,290× | 100,00% / 249,7 / 4,000× | 85,19% / 175,4 / 1,173× |
| Circuit breaker | 100,00% / 234,1 / 1,290× | 100,00% / 189,6 / 1,304× | 85,19% / 164,4 / 1,123× |
| Policy cuối | 100,00% / 217,0 / 1,290× | 100,00% / 218,6 / 1,261× | 85,19% / 159,8 / 1,123× |

Từ bản khởi đầu tới lượt retry `503`, `errors` tăng từ 53 lên 69 request thành công và số lần gọi provider tăng từ 69 lên 89. Trong `outage`, thêm fallback phục vụ được cả 69 request nhưng cần 276 lượt gọi. Khi thêm breaker, số lượt gọi còn 90 và cả 69 request vẫn thành công. Breaker dùng kết quả của từng lượt gọi provider, mở sau 5 lỗi liên tiếp, đợi 2 giây và cho một request thăm dò qua. [Lượt trước](../results/before/chaos.json) · [Retry 503](../results/cp2/retry/chaos.json) · [Retry 429](../results/cp2/retry-429/chaos.json) · [Fallback](../results/cp2/fallback/chaos.json) · [Breaker](../results/cp2/breaker/chaos.json) · [Chaos cuối](../results/chaos.json)

**B2.** Policy cuối retry HTTP 503 vì lỗi quá tải hoặc gián đoạn ngắn có thể hết ở lần thử sau. Mỗi model có tối đa 3 lần gọi. Exponential backoff với full jitter chọn ngẫu nhiên trong 0–50 ms cho retry đầu và 0–100 ms cho retry thứ hai, với trần 200 ms cho khoảng jitter. Việc rải các lượt gọi giúp giảm retry đồng loạt. Với 400 hoặc 401, sửa dữ liệu đầu vào hoặc thông tin xác thực trước khi gửi lại. Fallback nhỏ giúp khôi phục phản hồi trong outage nhưng cần theo dõi `fallback_share` và chất lượng câu trả lời. [Policy](policy.py)

**B3.** Lượt retry 429 dùng `Retry-After` làm thời gian chờ tối thiểu. Trong `ratelimit`, số HTTP 200 tăng từ **69 lên 74 trên 81 request**, nhưng số request đạt ngưỡng 800 ms giảm từ **69 xuống 66**. p95 tăng từ 173,5 lên 1.175,2 ms và lượt gọi provider tăng từ 81 lên 106. Em ưu tiên tỷ lệ request tốt trong ngưỡng 800 ms, nên policy cuối chỉ retry 503. Quota provider tính theo key, nên cùng một key vẫn chịu quota đó khi đi qua model fallback. [Retry 503](../results/cp2/retry/chaos.json) · [Retry 429](../results/cp2/retry-429/chaos.json) · [Quota provider](../vlab/provider.py#L89)

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Bản thử đầu tiên dùng 8 token/giây và burst 8. Khi chạy toàn bộ lab, bucket này trả 429 cho 17/137 request baseline hợp lệ. Em điều chỉnh lên **10 token/giây và burst 12** để dung nạp dao động của tải Poisson và giữ tải tổng khoảng 15 req/s khi shop gửi 5 req/s và noisy dùng hết hạn mức. Mỗi request dùng một token. Ngưỡng shedding xử lý phần tải vượt công suất trong các đợt dồn. Khóa bảo vệ thao tác nạp và trừ token, còn thời gian nạp được đo bằng đồng hồ monotonic. [Baseline của bản 8/8](../results/cp3/initial-policy/baseline.json) · [Log 429](../results/cp3/initial-policy/baseline.requests.jsonl) · [Policy](policy.py)

**C2.** Khi gateway quan sát ít nhất 10 request đang xử lý, hook trả 503 với `reason=shed`. Ngưỡng này dành khoảng đệm nhỏ trên 6 slot của model chính. Từ chối ngay tránh giữ thêm request trong hàng đợi và giúp các request đã được nhận có cơ hội hoàn thành trong SLO. Bucket từ chối riêng theo tenant với HTTP 429 và `reason=tenant_rate_limit`.

| Lượt đo | `shop.good_rate` | `shop` p95 TTFT (ms) | `noisy.good_rate` | `noisy` HTTP 200 |
|---|---:|---:|---:|---:|
| Trước CP3 | 13,89% | 9.998,2 | 6,56% | 250/305 |
| Chỉ token bucket, 8 req/s và burst 8 | 100,00% | 421,6 | 28,52% | 87/305 |
| Policy cuối, 10 req/s và burst 12 | 94,44% | 263,1 | 34,10% | 104/305 |

Ở lượt cuối, gateway trả 429 do token bucket cho 194 request của noisy và trả 503 do shedding cho 7 request của noisy. Tỷ lệ request tốt của shop đạt 94,44% so với ngưỡng 90%. [Trước CP3](../results/before-c/fairness.json) · [Chỉ token bucket](../results/cp3/bucket/fairness.json) · [Fairness cuối](../results/fairness.json) · [Log cuối](../results/fairness.requests.jsonl)

**C3.** Khi chạy ba gateway, bucket trong RAM được nhân bản theo tiến trình. Nếu request của một tenant phân tán đều, tenant có thể nhận tới ba phần ngân sách độc lập. Với quota dùng chung, lưu bucket theo tenant ở Redis và dùng một script Lua nguyên tử để nạp, kiểm và trừ token. Tính phí theo token đầu vào và đầu ra, có thể giữ trước phần ước lượng rồi đối soát khi stream kết thúc. Điều này kiểm soát cả request dài lẫn request ngắn. [Tài liệu phần C](../docs/GUIDE.md#phần-c-công-bằng-giữa-tenant-và-load-shedding-cp3)

## Phần D: Capacity, đầu gối, Little's law

**D1.** Tải open-loop đến theo lịch đã tạo, nên khi server chậm, tốc độ phát request vẫn được giữ. Goodput đếm số request trả 200 và đạt TTFT 800 ms trên mỗi giây của cửa sổ phát tải.

| Offered req/s | Goodput trước | Goodput sau | p95 TTFT trước (ms) | p95 TTFT sau (ms) |
|---:|---:|---:|---:|---:|
| 4 | 3,50 | 3,50 | 158,0 | 153,0 |
| 8 | 6,33 | 6,33 | 220,6 | 198,2 |
| 12 | 11,83 | 11,50 | 387,7 | 339,2 |
| 16 | 16,33 | 15,83 | 815,8 | 358,3 |
| 20 | 7,00 | 15,67 | 1.556,2 | 399,1 |
| 24 | 7,00 | 15,67 | 3.154,0 | 453,0 |
| 28 | 3,33 | 16,17 | 5.167,3 | 480,2 |

Bản khởi đầu sụt goodput từ 16,33 xuống 7,00 giữa bậc 16 và 20 req/s. Với policy cuối, goodput ở vùng từ 16 đến 28 req/s nằm trong khoảng 15,67–16,17 req/s. Bậc đầu tiên hụt good_rate 99% chuyển từ **16** sang **12 req/s**. Ở bậc 12, tỷ lệ thành công là 97,18%, good_rate là 97,18% và p95 TTFT là 339,2 ms. Goodput ở 28 req/s bằng **100,00%** goodput cao nhất của lượt đo và đạt ngưỡng 80%. [Ramp trước](../results/before/ramp.csv) · [Meta trước](../results/before/ramp_meta.json) · [Ramp cuối](../results/ramp.csv) · [Meta cuối](../results/ramp_meta.json)

**D2.** Với 137 request khởi đầu thành công gọi `main-large` đúng một lần, `total_ms` trung bình là **402,36 ms**. Dùng thời gian này làm đại diện gần đúng cho thời gian giữ slot `W`, Little’s law cho **6 / 0,40236 ≈ 14,91 req/s**. `total_ms` còn tính thời gian qua gateway và phần chờ, nên đây là ước lượng từ góc nhìn client. Các bậc ramp ngắn có dao động do mẫu Poisson và do goodput tính trên thời gian phát tải. [Log baseline](../results/before/baseline.requests.jsonl) · [Cấu hình slot](../vlab/provider.py#L29)

**D3.** Với 60 req/s, phép tính theo năng lực ước lượng của model chính cho `ceil(60 / 14,91) = 5` replica provider. Em dự trù **5 replica gateway ghép 1:1 với 5 replica provider** để giữ topology giống bài đo. Giả định tải và quota được phân bổ cân bằng, cấu hình và thời gian xử lý tương đương, các replica không tranh chấp tài nguyên, và ngân sách tenant được điều phối chung. Cần đo lại SLO khi chạy 60 req/s thực tế. Cấu hình gateway độc lập với provider cần một phép đo capacity riêng cho gateway.

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Burn rate là tỷ lệ lỗi trong cửa sổ chia cho 1% ngân sách lỗi của SLO. Rule chỉ kích hoạt khi cả cửa sổ dài và ngắn đều vượt ngưỡng. Với lưu lượng đều, phần ngân sách tương đương được tính bằng `burn_rate × độ dài cửa sổ / 30 ngày`.

| Rule | Mức độ | Cửa sổ dài / ngắn | Burn rate | Ngân sách tương đương |
|---|---|---|---:|---:|
| `page-fast` | page | 60 / 5 phút | 14,4× | 2% |
| `page-slow` | page | 360 / 30 phút | 6× | 5% |
| `ticket-chronic` | ticket | 4.320 / 360 phút | 1× | 10% |

Replay cuối page fast_burn sau 34 phút, page slow_burn sau 273 phút và tạo ticket cho chronic sau 2200 phút. Chronic chỉ tạo ticket, blip đi qua mà không phát cảnh báo, và noise_pages bằng 0. Lượt mẫu có 5 page nhiễu, page cả `blip` lẫn `chronic` và chưa tạo ticket cho `chronic`. [Luật hiện tại](alerts.json) · [Replay trước](../results/before/alerts.json) · [Replay cuối](../results/alerts.json)

**E2. Runbook cho `page-fast`**

1. **Xác nhận và phân loại.** SRE trực xác nhận page và mở incident. Xem burn rate 5 phút và 60 phút, lượng request, tỷ lệ HTTP 200, `good_rate` và p95 TTFT theo tenant và model. Cùng lúc xem 429/503/504 để phân biệt quota, quá tải và timeout.
2. **Khoanh vùng.** Lọc log theo `tenant`, `status`, `reason`, `model`, `fallback` và `attempts`. Đối chiếu `ttft_ms` với `total_ms` và nối span qua `correlation_id`. So sánh tỷ lệ dùng fallback, lỗi theo model và số lượt gọi provider trên mỗi request để kiểm tra outage hoặc retry amplification. [Ví dụ log](../results/cp2/breaker/chaos-outage.requests.jsonl) · [Span baseline](../results/baseline.spans.jsonl)
3. **Giảm thiểu theo tín hiệu.** Nếu lỗi tập trung ở model chính, xác nhận breaker đang chặn model lỗi và fallback đang trả HTTP 200. Nếu lỗi tập trung ở tenant gửi dồn, hạ tải tenant đó theo từng bước và theo dõi `shop.good_rate`. Nếu hàng đợi tăng trên nhiều tenant, dùng shedding để giới hạn request đang xử lý. Nếu provider 429 theo key, chờ hồi quota hoặc liên hệ đội quản lý quota, đồng thời xem amplification trước khi thay đổi retry.
4. **Escalate và đóng.** Escalate cho chủ gateway và đầu mối provider nếu sau hai cửa sổ ngắn liên tiếp burn vẫn vượt ngưỡng hoặc fallback cũng lỗi trên nhiều tenant. Ghi người phụ trách, thời điểm và chỉ số cho từng thay đổi. Khi burn ngắn ổn định dưới ngưỡng, tỷ lệ thành công và TTFT đã hồi phục, theo dõi đến khi cặp điều kiện page hết hiệu lực rồi hoàn tác dần biện pháp tạm thời. Chốt timeline và mở việc theo dõi phần ngân sách đã tiêu.

**E3. Postmortem mô phỏng — `fast_burn`**

- **Tóm tắt và tác động.** Sự cố mô phỏng kéo dài 60 phút, với tỷ lệ lỗi đặt trong replay là 25%. Sự cố tiêu **4,66%** ngân sách lỗi 30 ngày. Replay ghi tác động ở cấp hệ thống. Phân bố lỗi theo tenant cần dữ liệu chi tiết hơn.
- **Timeline.** Phút 7.800 bắt đầu sự cố. Phút 7.834, luật page phát hiện sau 34 phút. Phút 7.860 kết thúc khoảng bơm lỗi, tính theo mốc cuối loại trừ của replay. [Số liệu replay](../results/alerts.json)
- **Giả thuyết nguyên nhân.** Model chính có thể gặp một đợt 503 kéo dài. Retry trong lúc model suy giảm có thể khuếch đại tải. Để xác minh, cần đối chiếu 503 theo model, `attempts`, `fallback_share` và thời điểm breaker mở. Bài replay cung cấp tỷ lệ lỗi theo phút, nên đây là giả thuyết vận hành.
- **Điều làm tốt và việc cải thiện.** Cảnh báo bắt sự cố trong lượt replay và tránh page do `blip`. Độ trễ 34 phút cho thấy cần theo dõi thêm tín hiệu sớm theo model. Chủ gateway bổ sung biểu đồ lỗi theo model, trạng thái breaker và amplification trước lượt diễn tập kế tiếp. SRE trực bổ sung hướng chuyển fallback và điều kiện rollback vào runbook. Đội nền tảng chạy lại diễn tập outage và kiểm tra cả TTFT, tỷ lệ thành công và tải provider.

## Ghi chú dùng AI

Dùng Codex để đọc repo, giải thích các cơ chế, hỗ trợ triển khai `policy.py` và `alerts.json`. Em đã chạy các lệnh baseline, chaos, fairness, ramp, burn và các phép đo kết quả trong quá trình làm bài. Các số trong báo cáo được đối chiếu với log và tệp tổng hợp do `lab.py` tạo. Lượt cuối chạy `lab.py all` với cấu hình nộp và kiểm tra dấu vân tay bằng `labkit`.
