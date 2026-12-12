"""Curriculum & interview bank for pocket-postgres (Basic -> Mid -> Advanced)."""

SPEC = {
	"app_id": "pocket-postgres",
	"title": "PostgreSQL Mastery",
	"tagline": "Cơ bản -> MVCC/Index -> Partition/Replication & Phỏng vấn thực chiến",
	"lessons": [
		{
			"id": "pg_arch",
			"level": "basic",
			"title": "Kiến trúc Postgres, Shared Buffers & WAL",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Process-per-connection & Bộ nhớ (Shared Buffers vs OS Page Cache)",
					"body": (
						"1) Process-per-connection: Mỗi kết nối client tới Postgres sinh ra 1 OS backend process riêng (tốn ~5–10MB RAM/process + context switch + tranh chấp ProcArray lock). Vì vậy 2.000 kết nối trực tiếp dễ làm sập RAM server.\n"
						"2) Dual Caching: Khi đọc/ghi, Postgres kiểm tra Shared Buffers (các page 8KB của riêng Postgres, thường set ~25% RAM). Nếu miss, nó gọi syscall đọc qua OS Page Cache (~50% RAM còn lại) rồi mới xuống đĩa.\n"
						"3) Dirty Pages: Dữ liệu sửa trên Shared Buffers chưa xuống Heap ngay mà được Background Writer / Checkpointer đẩy định kỳ."
					),
					"diagram": (
						"[App Pods x500] ──▶ [PgBouncer Pool]\n"
						"                        │ (20 conns)\n"
						"                        ▼\n"
						"[Backend Proc] ──▶ [Shared Buffers 8KB]\n"
						"      │                 │ (Checkpoint)\n"
						"      ▼                 ▼\n"
						"[WAL (Seq Write)]   [Heap / Index Disk]"
					),
					"code": "SHOW wal_level; -- replica / logical\nSHOW shared_buffers; -- thường ~25% RAM server",
					"takeaway": "Postgres dùng process-per-connection (nên cần PgBouncer); kết hợp Shared Buffers + OS Page Cache.",
				},
				{
					"tag": "Thực tế",
					"heading": "Tại sao WAL (Write-Ahead Log) giúp ghi vừa nhanh vừa an toàn?",
					"body": (
						"1) Random I/O vs Sequential I/O: Cập nhật trực tiếp vào các page 8KB nằm rải rác trên đĩa (Heap & nhiều B-Tree) là random I/O rất chậm.\n"
						"2) Nguyên tắc Write-Ahead: Postgres chỉ ghi thay đổi tuần tự vào cuối file WAL (sequential write cực nhanh) và gọi `fsync` rồi báo COMMIT thành công ngay.\n"
						"3) Crash Recovery: Nếu mất điện trước khi Checkpointer flush dirty pages từ RAM xuống Heap, lúc khởi động lại Postgres replay WAL từ checkpoint gần nhất -> không mất dữ liệu (Durability)."
					),
					"fact": "Lệnh `CHECKPOINT` tự động gom các dirty page đẩy xuống đĩa để giới hạn thời gian replay WAL khi restart.",
					"takeaway": "WAL biến random write thành sequential write và đảm bảo chữ D (Durability) trong ACID.",
				},
				{
					"tag": "Phỏng vấn",
					"heading": "Câu hỏi: Vì sao không cho 2.000 app pod kết nối thẳng Postgres?",
					"body": "Trả lời: Vì mỗi connection tốn ~5–10MB RAM + OS context switch + tranh chấp lock nội bộ. Giải pháp chuẩn là đặt PgBouncer ở chế độ Transaction Pooling để tái sử dụng vài chục backend connections.",
					"takeaway": "Luôn nhắc tới Process-per-connection và PgBouncer Transaction Pooling.",
				},
			],
		},
		{
			"id": "pg_mvcc",
			"level": "basic",
			"title": "MVCC, xmin/xmax & Autovacuum",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "UPDATE không ghi đè tại chỗ (Append-only Tuple)",
					"body": "Mỗi dòng (tuple) có xmin (tx tạo) và xmax (tx xoá/cũ). Khi UPDATE, Postgres đánh dấu xmax dòng cũ và chèn phiên bản mới. Nhờ vậy người đọc (SELECT) KHÔNG BAO GIỜ bị chặn bởi người ghi (Writer).",
					"diagram": (
						"UPDATE row id=1:\n"
						" [v1: xmin=100, xmax=105] (Dead tuple)\n"
						" [v2: xmin=105, xmax=0  ] (Live row)\n"
						"   ▲\n"
						"   └── Reader (tx 102) đọc v1\n"
						"       Writer (tx 105) ghi v2 -> 0 block!"
					),
					"code": "SELECT ctid, xmin, xmax, id FROM orders LIMIT 3;",
					"takeaway": "Readers don't block writers, writers don't block readers nhờ MVCC.",
				},
				{
					"tag": "Bẫy",
					"heading": "Dead Tuples, Table Bloat & Transaction ID Wraparound",
					"body": "Dòng cũ sau UPDATE/DELETE trở thành dead tuple. Nếu Autovacuum bị tắt hoặc bị 1 transaction mở quá lâu (idle in transaction) chặn lại, bảng phình to (bloat), query chậm dần và có nguy cơ XID wraparound.",
					"code": "SELECT pid, state, now() - xact_start AS age FROM pg_stat_activity WHERE state != 'idle';",
					"takeaway": "Luôn set idle_in_transaction_session_timeout để tránh chặn Autovacuum.",
				},
				{
					"tag": "Why-Not",
					"heading": "Hỏi ngược: Tại sao COUNT(*) không trả về 0ms từ 1 biến đếm tổng?",
					"body": (
						"1) Do MVCC: tại cùng 1 thời điểm, Tx A (mở lúc 10:00:01) và Tx B (mở lúc 10:00:05) có thể nhìn thấy số dòng sống (xmin/xmax) KHÁC NHAU. Không thể có 1 con số duy nhất đúng cho mọi session.\n"
						"2) Nếu dùng 1 biến đếm chung rồi khoá lại mỗi lần INSERT/DELETE, toàn bộ hệ thống sẽ nghẽn cổ chai ở 1 lock duy nhất (mất hết lợi thế song song của MVCC).\n"
						"3) Vì vậy Postgres phải quét Index (hoặc Heap) kiểm tra Visibility Map xem từng dòng có hợp lệ với snapshot hiện tại không."
					),
					"fact": "Ngoại lệ: Nếu bảng ít ghi và Visibility Map đánh dấu các trang đều `all-visible`, Index-Only Scan vẫn đếm rất nhanh; trên dashboard chỉ cần số gần đúng hãy đọc `reltuples` từ `pg_class` (~0ms).",
					"takeaway": "MVCC đổi tốc độ COUNT(*) lấy khả năng đọc-ghi song song không khoá lẫn nhau.",
				},
			],
		},
		{
			"id": "pg_index",
			"level": "mid",
			"title": "B-Tree, GIN, Partial & Covering Index (INCLUDE)",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Chọn đúng loại Index theo kiểu dữ liệu & truy vấn",
					"body": "B-Tree (mặc định): dùng cho =, <, >, BETWEEN, ORDER BY. GIN: dùng cho JSONB, Array, Full-text tsvector. BRIN: siêu nhỏ cho bảng log/time-series hàng tỷ dòng sắp xếp theo thời gian.",
					"diagram": (
						"Covering Index (email) INCLUDE (name):\n"
						"  [B-Tree Leaf: email + name]\n"
						"         │\n"
						"         └── Trả thẳng (Index-Only Scan)\n"
						"             (Không cần nhảy xuống Heap!)"
					),
					"code": "CREATE INDEX idx_orders_open ON orders (created_at) WHERE status = 'PENDING';\nCREATE INDEX idx_users_email_inc ON users (email) INCLUDE (name);",
					"takeaway": "Partial Index giảm kích thước index; INCLUDE giúp Index-Only Scan không chạm Heap.",
				},
				{
					"tag": "Bẫy",
					"heading": "Vì sao tạo Index rồi mà Postgres vẫn Seq Scan?",
					"body": "1) Bảng còn quá nhỏ. 2) Query lấy >15–20% số dòng bảng. 3) Bọc cột trong hàm: WHERE LOWER(email)=... (phải tạo expression index). 4) Lệch kiểu dữ liệu hoặc Composite Index sai thứ tự cột trái nhất.",
					"code": "-- Sai: WHERE DATE(created_at) = '2026-12-01'\n-- Đúng: WHERE created_at >= '2026-12-01' AND created_at < '2026-12-02'",
					"takeaway": "Luôn giữ cột index trần (sargable), không bọc hàm lên cột khi WHERE.",
				},
				{
					"tag": "Why-Not",
					"heading": "Hỏi ngược: Sao không nhét thẳng cột SELECT vào Composite Index luôn mà tách INCLUDE?",
					"body": (
						"Ví dụ query: WHERE tenant_id=10 AND status='paid' AND created_at>='2026-12-01' ORDER BY created_at DESC, nhưng SELECT thêm total_amount:\n\n"
						"1) Cột SELECT không tham gia lọc/sắp xếp: Nếu đưa total_amount vào Key thứ 4, B-Tree phải duy trì thứ tự sắp xếp theo total_amount bên trong từng nhóm (tenant_id, status, created_at) -> tăng chi phí so sánh và tách trang (page split) vô ích.\n"
						"2) Phình Branch Nodes & giảm Fan-out RAM: Key của B-Tree nằm ở CẢ Branch/Internal nodes (tầng điều hướng giữ trong RAM) lẫn Leaf nodes. INCLUDE (non-key) CHỈ nằm ở Leaf nodes -> giữ tầng Branch mỏng, chứa nhiều nhánh hơn trên mỗi page 8KB, ít đẩy hot pages khỏi shared_buffers.\n"
						"3) Chi phí khi UPDATE cột payload: Nếu total_amount hay đổi (hoàn tiền, chỉnh giá), khi là Key mọi thay đổi tác động trực tiếp lên đường dẫn sắp xếp khoá gây phân mảnh; khi ở INCLUDE chỉ cập nhật payload ở lá.\n"
						"4) Tái sử dụng & Giới hạn key length: Một key gọn (tenant_id, status, created_at) phục vụ chung nhiều query chỉ khác cột SELECT; ngoài ra nhiều DBMS giới hạn max key length nhưng INCLUDE chứa được payload lớn hơn."
					),
					"diagram": (
						"Composite Key (a,b,c,d): d nằm ở CẢ Branch + Leaf\n"
						"INCLUDE (d) trên (a,b,c): d CHỈ ở Leaf (nhẹ Branch!)"
					),
					"fact": "Khi nào dùng Composite thuần? (a) Khi thật sự lọc/JOIN/GROUP BY/ORDER BY cột đó; (b) MySQL InnoDB không hỗ trợ INCLUDE nên vẫn phải đặt cột cover ở cuối key; (c) Bảng rất ít ghi và cột nhỏ gọn.",
					"takeaway": "Tách rạch ròi giữa Tìm kiếm/Sắp xếp (Key) và Dữ liệu trả về (INCLUDE Payload).",
				},
			],
		},
		{
			"id": "pg_explain",
			"level": "mid",
			"title": "Đọc EXPLAIN (ANALYZE, BUFFERS) & 3 Thuật toán Join",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Cost vs Actual Time, Buffers & Cache Hit",
					"body": (
						"1) EXPLAIN thường chỉ đoán từ thống kê `pg_statistic`; EXPLAIN (ANALYZE, BUFFERS) chạy thật và in ra thời gian + số page 8KB thực sự đọc.\n"
						"2) Soi `estimated rows` vs `actual rows`: nếu lệch >10x (vd: đoán 5 dòng mà thật là 500.000 dòng) -> planner chọn sai thuật toán Join -> chạy `ANALYZE` ngay!\n"
						"3) Soi `Buffers`: `shared hit` (trúng RAM) vs `shared read` (phải đọc đĩa vật lý) vs `temp written` (tràn `work_mem` ra file tạm trên đĩa)."
					),
					"code": "EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM orders WHERE user_id = 42;",
					"takeaway": "So sánh estimated vs actual rows và xem Buffers shared hit/read/temp để tìm đúng điểm nghẽn I/O.",
				},
				{
					"tag": "Thực tế",
					"heading": "Nested Loop vs Hash Join vs Merge Join",
					"body": (
						"1) Nested Loop: Duyệt từng dòng bảng ngoài, tra B-Tree bảng trong -> nhanh nhất khi bảng ngoài nhỏ (< vài nghìn dòng) và bảng trong có Index.\n"
						"2) Hash Join: Build bảng băm của bảng nhỏ hơn vào RAM (`work_mem`), rồi quét bảng lớn đối chiếu O(1) -> tối ưu cho 2 bảng vừa/lớn join bằng `=`.\n"
						"3) Merge Join: Kẹp 2 đầu đã sắp xếp sẵn (từ Index hoặc Sort) chạy 1 lượt song song -> cực nhanh với tập rất lớn đã sort."
					),
					"fact": "Nếu Hash Join hoặc Sort bị tràn `work_mem`, Postgres ghi `temp read/written` xuống đĩa làm chậm gấp 10–50 lần.",
					"takeaway": "Hiểu rõ điều kiện tối ưu của từng Join và chỉnh `work_mem` theo session cho query nặng.",
				},
			],
		},
		{
			"id": "pg_lock",
			"level": "mid",
			"title": "Isolation Levels, Lock Ordering, NOWAIT & SKIP LOCKED",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Read Committed (mặc định) vs Repeatable Read vs Serializable",
					"body": (
						"1) Read Committed: Mỗi câu lệnh (statement) thấy snapshot đã commit mới nhất tại thời điểm lệnh đó bắt đầu -> dễ dính Lost Update nếu app đọc-rồi-cộng (`SELECT qty` -> tính ở app -> `UPDATE qty`).\n"
						"2) Repeatable Read: Toàn bộ transaction dùng 1 snapshot cố định; nếu 2 tx cùng UPDATE 1 dòng, tx đến sau bị abort với `ERROR: could not serialize access due to concurrent update`.\n"
						"3) Giải pháp chuẩn: dùng atomic `UPDATE ... WHERE qty >= $2 RETURNING qty` hoặc `SELECT ... FOR UPDATE`."
					),
					"code": (
						"-- Job queue an toàn không đụng lock giữa các worker:\n"
						"SELECT id, payload FROM jobs\n"
						"WHERE status = 'NEW'\n"
						"ORDER BY id\n"
						"LIMIT 10\n"
						"FOR UPDATE SKIP LOCKED;"
					),
					"takeaway": "SKIP LOCKED biến Postgres thành job queue an toàn không đụng lock; atomic UPDATE chống Lost Update ở Read Committed.",
				},
				{
					"tag": "Staff/Principal",
					"heading": "Deadlock & Lock Ordering: Phá vỡ vòng chờ (Circular Wait)",
					"body": (
						"1) Nguyên nhân Deadlock: Tx1 khoá row id=10 rồi xin khoá id=20; cùng lúc Tx2 khoá id=20 rồi xin khoá id=10 -> chờ vòng tròn.\n"
						"2) Vì sao `ORDER BY id` phá vỡ Deadlock? Khi mọi transaction đều Acquire Lock theo CÙNG MỘT THỨ TỰ toàn cục (tăng dần theo PK `id`), đồ thị chờ (Wait-For Graph) trở thành DAG không chu trình -> triệt tiêu Circular Wait!\n"
						"3) Bẫy `UPDATE ... WHERE id = ANY($1)`: Postgres KHÔNG đảm bảo thứ tự khoá nếu plan dùng Hash/Seq Scan! Phải khoá trước bằng CTE `SELECT id FROM ... WHERE id = ANY($1) ORDER BY id FOR UPDATE`, rồi mới `UPDATE`.\n"
						"4) Timeout & Fail-fast: Luôn đặt `SET LOCAL lock_timeout = '2s'` (tránh kẹt dây chuyền sau `ALTER TABLE` hoặc row lock lâu). `deadlock_timeout` (mặc định 1s) là thời gian Postgres chờ trước khi chạy Deadlock Detector — không nên đặt quá nhỏ vì tốn CPU kiểm tra đồ thị."
					),
					"code": (
						"-- AN TOÀN: Khoá theo thứ tự id tăng dần trước khi trừ tồn kho nhiều SKU\n"
						"BEGIN;\n"
						"SET LOCAL lock_timeout = '1500ms';\n"
						"WITH locked AS (\n"
						"  SELECT id FROM inventory\n"
						"  WHERE id = ANY($1::bigint[])\n"
						"  ORDER BY id ASC\n"
						"  FOR UPDATE\n"
						")\n"
						"UPDATE inventory i\n"
						"SET qty = i.qty - req.qty\n"
						"FROM unnest($1::bigint[], $2::int[]) AS req(id, qty)\n"
						"WHERE i.id = req.id AND i.qty >= req.qty;\n"
						"COMMIT;"
					),
					"fact": "`NOWAIT` báo lỗi ngay (`55P03: lock_not_available`) nếu dòng đang bị khoá (hợp với API cần fail-fast để user thử lại); `SKIP LOCKED` bỏ qua dòng đang bị khoá (hợp với worker/queue).",
					"takeaway": "Sort `ORDER BY id` trong CTE `FOR UPDATE` trước khi UPDATE nhiều dòng; đặt `lock_timeout` để tránh pile-up.",
				},
				{
					"tag": "Why-Not",
					"heading": "Hỏi ngược: Sao không dùng bảng SKIP LOCKED thay hẳn Kafka/RabbitMQ cho mọi hệ thống?",
					"body": (
						"1) Write Amplification & Bloat: Mỗi job đi qua trạng thái NEW -> PROCESSING -> DONE là ít nhất 2–3 lần UPDATE/DELETE trên Heap, sinh hàng triệu Dead Tuples ở tải >5.000–10.000 job/s -> Autovacuum & WAL IOPS quá tải, kéo chậm cả DB OLTP chính.\n"
						"2) Thiếu Fan-out & Replay: 1 event 'OrderCreated' cần 4 service (Payment, Inventory, Email, Analytics) cùng đọc độc lập với tốc độ khác nhau, hoặc cần tua lại (replay) 7 ngày trước — DB table xoá/update xong là mất dấu.\n"
						"3) Connection exhaustion: Hàng trăm worker polling `SELECT ... FOR UPDATE SKIP LOCKED` mỗi 100ms đốt liên tục connection & CPU DB."
					),
					"fact": "Ngoại lệ: Với hệ thống vừa (<300–500 job/s) hoặc muốn kiến trúc đơn giản tối đa (không phải vận hành thêm Kafka/RabbitMQ), `SKIP LOCKED` + `LISTEN/NOTIFY` trên Postgres lại là lựa chọn cực kỳ thực tế.",
					"takeaway": "SKIP LOCKED cho job queue nhẹ cùng DB; Kafka/RabbitMQ cho fan-out nhiều consumer, replay log và throughput cao.",
				},
			],
		},
		{
			"id": "pg_scale",
			"level": "adv",
			"title": "Partitioning, Keyset Pagination & Streaming Replication",
			"steps": [
				{
					"tag": "Nâng cao",
					"heading": "Declarative Partitioning & Keyset Pagination",
					"body": "OFFSET 1000000 buộc Postgres đọc và vứt 1 triệu dòng. Dùng Keyset (WHERE id < last_id LIMIT 20) giữ O(log N). Partitioning theo tháng giúp DROP PARTITION tức thì thay cho DELETE gây bloat.",
					"code": "SELECT id, total FROM orders WHERE id < 95000 ORDER BY id DESC LIMIT 20;",
					"takeaway": "Keyset pagination cho tốc độ hằng số; Partitioning giúp Partition Pruning & DROP nhanh.",
				},
				{
					"tag": "Nâng cao",
					"heading": "Async vs Sync Replication & Replication Lag",
					"body": "Async Replication nhanh nhưng có thể mất vài ms WAL khi Primary chết. Sync Replication bảo toàn dữ liệu nhưng tăng latency ghi theo RTT mạng. Đọc ngay sau khi ghi (Read-your-own-writes) phải route về Primary.",
					"takeaway": "Route write + critical read-after-write về Primary; report nặng đưa sang Read Replica.",
				},
			],
		},
		{
			"id": "pg_sql_patterns",
			"level": "mid",
			"title": "Window Functions, CTE, UPSERT & Bẫy NULL (NOT IN)",
			"steps": [
				{
					"tag": "Thực tế",
					"heading": "Window Functions (ROW_NUMBER, RANK, LAG/LEAD) & CTE",
					"body": "Window Function tính toán trên nhóm dòng (OVER PARTITION BY) mà KHÔNG gộp dòng như GROUP BY — cực hay dùng để lấy Top-N mỗi nhóm hoặc so sánh tháng này với tháng trước (LAG). Từ Postgres 12+, CTE không đệ quy được inline tự động trừ khi ghi `AS MATERIALIZED`.",
					"code": "SELECT user_id, total, ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY created_at DESC) AS rn FROM orders;",
					"fact": "Phân biệt: ROW_NUMBER() ra 1,2,3,4; RANK() khi hoà ra 1,1,3; DENSE_RANK() ra 1,1,2.",
					"takeaway": "Dùng ROW_NUMBER() + CTE hoặc LATERAL JOIN để lấy Top-N bản ghi mới nhất mỗi user cực sạch.",
				},
				{
					"tag": "Bẫy",
					"heading": "UPSERT (ON CONFLICT) & Bẫy chết người của NOT IN khi có NULL",
					"body": "Nếu subquery trong `WHERE id NOT IN (SELECT user_id FROM banned)` chứa dù chỉ 1 giá trị NULL, toàn bộ câu `NOT IN` trả về **0 dòng** (vì `x != NULL` là UNKNOWN)! Hãy luôn dùng `NOT EXISTS` hoặc lọc `IS NOT NULL`. Dùng `INSERT ... ON CONFLICT (key) DO UPDATE` cho Upsert nguyên tử.",
					"code": "INSERT INTO daily_stats (day, views) VALUES ('2026-12-10', 1)\nON CONFLICT (day) DO UPDATE SET views = daily_stats.views + 1;",
					"fact": "Không dùng `NOT IN` với subquery nullable; `NOT EXISTS` vừa an toàn với NULL vừa tối ưu Anti-Join tốt hơn!",
					"takeaway": "Luôn chọn NOT EXISTS thay NOT IN; dùng ON CONFLICT DO UPDATE (hoặc DO NOTHING) cho idempotency.",
				},
			],
		},
		{
			"id": "pg_cdc_pitr",
			"level": "adv",
			"title": "PITR Backup, Logical Replication & Outbox Pattern (CDC)",
			"steps": [
				{
					"tag": "Nâng cao",
					"heading": "PITR (Point-in-Time Recovery) & Outbox Pattern",
					"body": "pg_dump chỉ khôi phục tới đúng lúc dump. Để khôi phục về đúng giây trước khi lỡ tay `DELETE` nhầm production, dùng Base Backup + WAL Archiving (PITR). Với microservices, dùng Transactional Outbox (ghi event vào bảng outbox cùng transaction DB) + Debezium đọc Logical Replication WAL đẩy sang Kafka.",
					"diagram": (
						"┌─ DB Transaction ──────────────┐\n"
						"│ 1. INSERT INTO orders ...     │\n"
						"│ 2. INSERT INTO outbox_events  │\n"
						"└──────────────┬────────────────┘\n"
						"               ▼ (WAL Logical)\n"
						"      [Debezium CDC] ──▶ [Kafka]"
					),
					"code": "pg_basebackup -D /backup/base -Fp -Xs -P\n-- recovery.signal: recovery_target_time = '2026-12-10 08:00:00'",
					"fact": "Transactional Outbox + Logical Replication WAL đảm bảo KHÔNG BAO GIỜ bị lệch dữ liệu giữa DB và Kafka (Dual-Write problem).",
					"takeaway": "PITR = pg_basebackup + WAL archive; Outbox + Debezium giải quyết bài toán Dual-Write.",
				},
				{
					"tag": "Why-Not",
					"heading": "Hỏi ngược: Đã có Outbox ở Producer rồi, sao Consumer vẫn cần Inbox Table?",
					"body": "Debezium/Kafka đảm bảo At-Least-Once. Nếu Consumer xử lý xong nghiệp vụ nhưng crash ngay trước khi commit offset Kafka, lần chạy lại sẽ nhận ĐÚNG message đó lần 2!",
					"code": "INSERT INTO inbox_messages(msg_id) VALUES ($1) ON CONFLICT DO NOTHING;",
					"takeaway": "Outbox bảo vệ đầu gửi (chống mất event); Inbox bảo vệ đầu nhận (chống xử lý trùng).",
				},
			],
		},
		{
			"id": "pg_senior_mig",
			"level": "adv",
			"title": "[Senior] Zero-Downtime Migration (Expand & Contract) & pg_stat_statements",
			"steps": [
				{
					"tag": "Thực chiến",
					"heading": "Thêm NOT NULL / Foreign Key trên bảng 100 triệu dòng không Lock",
					"body": "Lệnh `ALTER TABLE ... ADD CONSTRAINT ... CHECK (col IS NOT NULL)` mặc định quét toàn bảng dưới `AccessExclusiveLock` -> sập toàn bộ API! Trick chuẩn Senior: thêm constraint với **`NOT VALID`** (chỉ giữ lock vài ms cho metadata, áp dụng cho dòng mới ngay), sau đó chạy **`VALIDATE CONSTRAINT`** (chỉ giữ `ShareUpdateExclusiveLock`, đọc/ghi production vẫn chạy bình thường!).",
					"diagram": (
						"1) ADD CONSTRAINT chk NOT VALID   (Lock ~2ms!)\n"
						"2) Backfill batch 5.000 rows     (0 downtime)\n"
						"3) VALIDATE CONSTRAINT chk       (Đọc/Ghi vẫn chạy!)"
					),
					"code": "ALTER TABLE orders ADD CONSTRAINT chk_total_nn CHECK (total IS NOT NULL) NOT VALID;\n-- Sau khi backfill theo batch:\nALTER TABLE orders VALIDATE CONSTRAINT chk_total_nn;",
					"fact": "Trick: Khi đổi tên cột (Expand & Contract), đừng dùng RENAME COLUMN trực tiếp (làm code cũ chết ngay lúc rolling deploy). Hãy thêm cột mới -> Trigger/App ghi song song 2 cột -> Backfill -> Chuyển app đọc cột mới -> Xoá cột cũ.",
					"takeaway": "Luôn dùng NOT VALID + VALIDATE CONSTRAINT và Expand-Contract để migration 0-downtime.",
				},
				{
					"tag": "Debug Prod",
					"heading": "Soi pg_stat_statements, Index thừa & Cây Blocking Lock",
					"body": "Senior không đoán mò: bật `pg_stat_statements` để tìm top query tốn `total_exec_time` & `shared_blks_read`. Kiểm tra `pg_stat_user_indexes` tìm các index có `idx_scan = 0` nhưng tốn MB -> xoá bỏ để tăng tốc INSERT/UPDATE!",
					"code": "SELECT query, calls, round(mean_exec_time::numeric,2) AS ms, shared_blks_read\nFROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 10;\n-- Tìm Index thừa: SELECT indexrelname, idx_scan FROM pg_stat_user_indexes WHERE idx_scan = 0;",
					"fact": "Mỗi Index thừa trên bảng ghi nhiều làm chậm INSERT/UPDATE và ngăn HOT (Heap-Only Tuple) optimization của Postgres!",
					"takeaway": "Trade-off: Index tăng tốc đọc nhưng trả giá bằng tốc độ ghi + chặn HOT update.",
				},
			],
		},
		{
			"id": "pg_senior_ha",
			"level": "adv",
			"title": "[Senior] Multi-Tenancy (RLS vs Schema) & Patroni HA",
			"steps": [
				{
					"tag": "Kiến trúc",
					"heading": "Shared DB + Row-Level Security (RLS) vs Schema-per-tenant",
					"body": "Schema-per-tenant dễ backup từng khách nhưng >1.000 tenant sẽ làm phình catalog Postgres và PgBouncer/migration cực chậm. Shared Table + `tenant_id` + RLS (`CREATE POLICY`) scale tới hàng trăm nghìn tenant nhưng phải đánh index `(tenant_id, ...)` và test kỹ tránh rò rỉ dữ liệu.",
					"code": "ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;\nCREATE POLICY p_tenant ON invoices USING (tenant_id = current_setting('app.tenant_id')::uuid);",
					"fact": "Bẫy Senior: User có quyền BYPASSRLS hoặc table owner mặc định vượt qua RLS trừ khi thêm `FORCE ROW LEVEL SECURITY`!",
					"takeaway": "Dùng Shared Table + RLS + FORCE ROW LEVEL SECURITY cho SaaS nhiều tenant; chú ý PgBouncer transaction mode phải set `SET LOCAL app.tenant_id` trong transaction.",
				},
			],
		},
		{
			"id": "pg_vs_mysql",
			"level": "basic",
			"title": "PostgreSQL vs MySQL (InnoDB) & Phân quyền Role/pg_hba",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Heap Table (Postgres) vs Clustered Index (MySQL InnoDB)",
					"body": "MySQL InnoDB lưu toàn bộ dữ liệu nằm ngay trong lá của Primary Key B-Tree (Clustered Index) — nên PK to làm mọi Secondary Index phình theo. Postgres lưu dữ liệu ở Heap Table tách riêng, mọi Index (kể cả PK) đều trỏ tới `ctid` vật lý; UPDATE trong InnoDB sửa tại chỗ và đẩy bản cũ sang Undo Log, còn Postgres tạo tuple mới trên Heap.",
					"diagram": (
						"MySQL InnoDB: [PK B-Tree] chứa luôn Row Data\n"
						"Postgres:     [PK B-Tree] ──ctid──▶ [Heap Table]\n"
						"              [Idx 2    ] ──ctid──┘"
					),
					"fact": "Trong Postgres, dùng `UUID` làm PK không làm phình Secondary Index như MySQL InnoDB (dù vẫn nên dùng UUIDv7 để tránh phân mảnh B-Tree PK).",
					"takeaway": "So sánh PV: Heap+ctid vs Clustered Index; Append-only MVCC vs Undo Log; Process vs Thread-per-conn.",
				},
				{
					"tag": "Bảo mật",
					"heading": "Role, Schema & pg_hba.conf (scram-sha-256)",
					"body": "Postgres gộp User và Group thành `ROLE` (User chỉ là Role có quyền `LOGIN`). File `pg_hba.conf` kiểm soát ai được nối từ IP nào, DB nào, và xác thực kiểu gì (`scram-sha-256` bảo mật hơn `md5`). Luôn tạo role riêng cho app chỉ có quyền SELECT/INSERT/UPDATE/DELETE thay vì dùng superuser `postgres`.",
					"code": "CREATE ROLE app_user WITH LOGIN PASSWORD '...';\nGRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO app_user;",
					"fact": "Từ PostgreSQL 15+, quyền `CREATE` mặc định trên schema `public` đã bị thu hồi khỏi role `PUBLIC` để tăng bảo mật!",
					"takeaway": "Luôn áp dụng least-privilege (không chạy app bằng superuser) và dùng scram-sha-256 trong pg_hba.conf.",
				},
			],
		},
		{
			"id": "pg_types_range",
			"level": "adv",
			"title": "Range Types (tstzrange) & EXCLUDE USING gist",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "tstzrange vs tsrange & Quy ước nửa mở [)",
					"body": (
						"1) `tstzrange` vs `tsrange`: Luôn ưu tiên `tstzrange` (lưu theo UTC `TIMESTAMPTZ`) để không lệch giờ khi server/client khác timezone hoặc đổi giờ mùa hè (DST); chỉ dùng `tsrange` khi cố tình lưu giờ địa phương thuần tuý.\n"
						"2) Khoảng nửa mở `[)` (mặc định): `[10:00, 11:00)` bao gồm `10:00` nhưng KHÔNG gồm `11:00`. Nhờ vậy 2 lịch liên tiếp `[10:00, 11:00)` và `[11:00, 12:00)` chạm nhau ở `11:00` sẽ KHÔNG bị coi là trùng (`&&` trả về `false`)!\n"
						"3) Ràng buộc toàn vẹn: Luôn thêm `CHECK (NOT isempty(during) AND lower(during) < upper(during))` (và `lower_inc(during) AND NOT upper_inc(during)` nếu muốn ép chuẩn `[)`)."
					),
					"code": (
						"SELECT tstzrange('2026-05-01 10:00+07', '2026-05-01 11:00+07', '[)')\n"
						"    && tstzrange('2026-05-01 11:00+07', '2026-05-01 12:00+07', '[)'); -- false!"
					),
					"takeaway": "Dùng `tstzrange` nửa mở `[)` để hai slot kề nhau không overlap và không lệch timezone.",
				},
				{
					"tag": "Staff/Principal",
					"heading": "EXCLUDE USING gist + btree_gist + Partial WHERE",
					"body": (
						"1) Cần `CREATE EXTENSION btree_gist` vì mặc định GiST index không hỗ trợ toán tử `=` trên `BIGINT`/`UUID` (`room_id`).\n"
						"2) Partial Exclusion (`WHERE (status <> 'cancelled')`): Chỉ kiểm tra trùng trên các booking còn hiệu lực! Nếu thiếu `WHERE`, đơn đã huỷ vẫn khoá cứng khung giờ mãi mãi.\n"
						"3) 1 cột `during tstzrange` vs `(start_at, end_at)`: Dùng 1 cột `during` gọn hơn và tạo index trực tiếp; nếu app/ORM cần `start_at, end_at` riêng, dùng `GENERATED ALWAYS AS (tstzrange(start_at, end_at, '[)')) STORED` hoặc expression `tstzrange(start_at, end_at, '[)') WITH &&`."
					),
					"code": (
						"CREATE EXTENSION IF NOT EXISTS btree_gist;\n"
						"CREATE TABLE bookings (\n"
						"  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,\n"
						"  room_id BIGINT NOT NULL,\n"
						"  during tstzrange NOT NULL,\n"
						"  status TEXT NOT NULL DEFAULT 'confirmed',\n"
						"  CHECK (NOT isempty(during) AND lower(during) < upper(during)),\n"
						"  EXCLUDE USING gist (room_id WITH =, during WITH &&)\n"
						"    WHERE (status <> 'cancelled')\n"
						");"
					),
					"fact": "PostgreSQL dùng GiST index lock ở tầng Storage Engine nên chống double-booking tuyệt đối 100% kể cả 1.000 request bắn song song; lỗi trả về là `23P01` (`exclusion_violation`).",
					"takeaway": "`btree_gist` + `EXCLUDE USING gist ... WHERE (status <> 'cancelled')` chống double-booking ở tầng DB.",
				},
			],
		},
		{
			"id": "pg_enum_lookup",
			"level": "mid",
			"title": "ENUM vs TEXT + CHECK vs Lookup Table + FK",
			"steps": [
				{
					"tag": "So sánh DDL",
					"heading": "Full DDL cả 3 phương án lưu tập giá trị cố định",
					"body": (
						"1) `CREATE TYPE ... AS ENUM`: Lưu gọn 4 bytes trên đĩa, có thứ tự nội bộ, nhưng schema cứng.\n"
						"2) `TEXT + CHECK`: Lưu `varlena` bằng `VARCHAR`, kiểm tra qua `CHECK`, đổi rule không cần rewrite bảng.\n"
						"3) `Lookup Table + FK`: Bảng danh mục riêng chứa `code` + metadata (`label_vi`, `sort_order`, `is_active`) nối qua `REFERENCES`."
					),
					"code": (
						"-- 1) ENUM:\n"
						"CREATE TYPE order_status AS ENUM ('pending', 'paid', 'cancelled');\n"
						"CREATE TABLE orders_enum (id BIGINT PRIMARY KEY, status order_status NOT NULL);\n\n"
						"-- 2) TEXT + CHECK:\n"
						"CREATE TABLE orders_chk (\n"
						"  id BIGINT PRIMARY KEY,\n"
						"  status TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'cancelled'))\n"
						");\n\n"
						"-- 3) Lookup Table + FK (kèm metadata):\n"
						"CREATE TABLE order_statuses (\n"
						"  code TEXT PRIMARY KEY,\n"
						"  label_vi TEXT NOT NULL,\n"
						"  sort_order SMALLINT NOT NULL,\n"
						"  is_active BOOLEAN NOT NULL DEFAULT true\n"
						");\n"
						"CREATE TABLE orders_fk (\n"
						"  id BIGINT PRIMARY KEY,\n"
						"  status TEXT NOT NULL REFERENCES order_statuses(code)\n"
						");"
					),
					"takeaway": "Cả 3 đều đảm bảo toàn vẹn dữ liệu ở DB, nhưng chi phí migration và khả năng chứa metadata khác hẳn nhau.",
				},
				{
					"tag": "Trade-off",
					"heading": "Migration Trade-off & Khi nào chọn cách nào?",
					"body": (
						"1) `ENUM`: Thêm giá trị (`ALTER TYPE ... ADD VALUE 'refunded'`) được, nhưng **KHÔNG thể xoá hoặc đổi thứ tự** giá trị trực tiếp mà phải tạo type mới + rewrite cột.\n"
						"2) `TEXT + CHECK`: Thêm/bớt giá trị cực mượt bằng 2 bước `ADD CONSTRAINT ... NOT VALID` (~2ms lock) -> `VALIDATE CONSTRAINT` (không chặn đọc/ghi), phù hợp trạng thái code-driven ít đổi.\n"
						"3) `Lookup Table + FK`: Thêm/tắt (`is_active = false`), đổi `label_vi` hiển thị UI, sắp xếp `sort_order` chỉ bằng `INSERT/UPDATE` dữ liệu — **0 DDL migration**! Nhược điểm duy nhất là tốn thêm 1 FK lookup/join nhỏ (thường nằm gọn trong cache)."
					),
					"fact": "Dùng `TEXT + CHECK` cho enum kỹ thuật cố định (như `currency`, `channel`); dùng `Lookup Table` khi UI cần `label_vi`, `sort_order`, `is_active` hoặc business hay thêm loại mới.",
					"takeaway": "Tránh `ENUM` nếu giá trị có thể bị xoá/đổi; chọn `TEXT+CHECK` cho sự gọn nhẹ hoặc `Lookup Table` khi cần metadata.",
				},
			],
		},
		{
			"id": "pg_search_cte",
			"level": "adv",
			"title": "Full-Text Search (tsvector, GIN), pg_trgm & Recursive CTE",
			"steps": [
				{
					"tag": "Staff/Principal",
					"heading": "tsvector Generated Column, websearch_to_tsquery & GIN vs GiST",
					"body": (
						"1) Generated Stored Column (PG 12+): Dùng `tsv tsvector GENERATED ALWAYS AS (...) STORED` để Postgres tự động tính và lưu `tsvector` mỗi khi INSERT/UPDATE — không cần viết Trigger bảo trì.\n"
						"2) `websearch_to_tsquery`: Hỗ trợ cú pháp giống Google (`\"exact phrase\" -exclude OR other`) và **không bao giờ ném lỗi syntax** khi user gõ ký tự lạ (khác với `to_tsquery`).\n"
						"3) `GIN` vs `GiST` cho FTS: `GIN` (Inverted Index) tìm kiếm nhanh gấp ~3x và chính xác 100%, nhưng INSERT/UPDATE chậm hơn (nên bật `fastupdate = on` mặc định). `GiST` ghi nhanh hơn và index nhỏ hơn với từ vựng rất loãng, nhưng là lossy index (phải recheck lại Heap -> chậm khi đọc)."
					),
					"code": (
						"ALTER TABLE articles ADD COLUMN tsv tsvector\n"
						"  GENERATED ALWAYS AS (\n"
						"    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||\n"
						"    setweight(to_tsvector('english', coalesce(body, '')), 'B')\n"
						"  ) STORED;\n"
						"CREATE INDEX idx_articles_tsv ON articles USING gin (tsv);\n\n"
						"SELECT id, title, ts_rank(tsv, q) AS rank\n"
						"FROM articles, websearch_to_tsquery('english', '\"postgres lock\" -mysql') q\n"
						"WHERE tsv @@ q ORDER BY rank DESC LIMIT 20;"
					),
					"takeaway": "Dùng `GENERATED ALWAYS ... STORED` + `GIN` + `websearch_to_tsquery` cho Full-Text Search chuẩn production.",
				},
				{
					"tag": "Thực tế",
					"heading": "pg_trgm (gin_trgm_ops): Tăng tốc ILIKE '%abc%' & Fuzzy Similarity",
					"body": (
						"1) Vì sao B-Tree bó tay với `ILIKE '%coffee%'`? B-Tree sắp xếp từ trái sang phải nên chỉ dùng được cho prefix (`LIKE 'coffee%'`); wildcard ở đầu `%` buộc Postgres chạy Seq Scan.\n"
						"2) `pg_trgm` tách chuỗi thành các cụm 3 ký tự (trigram: `'  c'`, `' co'`, `'cof'`, ...) và đánh `GIN (name gin_trgm_ops)`. Nhờ vậy `ILIKE '%coffee%'`, regex `~*`, và tìm gần đúng `similarity(name, 'coffe')` / toán tử `%` đều chạy Index Scan tính bằng mili-giây!"
					),
					"code": (
						"CREATE EXTENSION IF NOT EXISTS pg_trgm;\n"
						"CREATE INDEX idx_prod_name_trgm ON products USING gin (name gin_trgm_ops);\n\n"
						"-- Chạy Index Scan thay vì Seq Scan:\n"
						"SELECT id, name, similarity(name, 'coffe') AS sim\n"
						"FROM products\n"
						"WHERE name ILIKE '%coffee%' OR name % 'coffe'\n"
						"ORDER BY sim DESC LIMIT 10;"
					),
					"fact": "Lưu ý: Với chuỗi tìm kiếm quá ngắn (1–2 ký tự như `'%a%'`), `pg_trgm` không đủ trigram nên có thể fallback về Seq Scan.",
					"takeaway": "Dùng `pg_trgm` + `gin_trgm_ops` cho `ILIKE '%...%'` và fuzzy search trước khi phải dựng Elasticsearch.",
				},
				{
					"tag": "Nâng cao",
					"heading": "Recursive CTE (WITH RECURSIVE) & ROLLUP/CUBE",
					"body": "Dùng `WITH RECURSIVE` để duyệt cây phân cấp (danh mục đa cấp, sơ đồ nhân sự, comment lồng nhau) chỉ trong 1 câu SQL gồm 2 phần: Anchor member + Recursive member nối bằng `UNION ALL`. Dùng `GROUP BY ROLLUP (year, month)` để ra sẵn dòng tổng phụ (subtotal) và tổng cộng.",
					"code": "WITH RECURSIVE tree AS (\n  SELECT id, parent_id, name, 0 AS depth FROM cats WHERE parent_id IS NULL\n  UNION ALL\n  SELECT c.id, c.parent_id, c.name, t.depth+1 FROM cats c JOIN tree t ON c.parent_id=t.id\n) SELECT * FROM tree;",
					"fact": "Luôn thêm điều kiện `depth < 20` hoặc `CYCLE` (PG 14+) trong Recursive CTE để tránh vòng lặp vô tận nếu dữ liệu cây bị lỗi vòng tròn!",
					"takeaway": "Recursive CTE giải quyết cây đa cấp trong 1 query; ROLLUP/CUBE/GROUPING SETS thay nhiều query báo cáo gộp lại.",
				},
			],
		},
	],
	"shorts": [
		{"id": "pgs1", "title": "MVCC", "core": "UPDATE tạo dòng mới (xmax/xmin), không khoá người đọc.", "analogy": "Giống Google Docs lưu bản nháp mới thay vì giật bút khỏi tay người đang đọc.", "one_liner": "Postgres dùng MVCC nên reader không block writer, nhưng cần Autovacuum dọn dead tuples."},
		{"id": "pgs2", "title": "WAL (Write-Ahead Log)", "core": "Ghi log tuần tự trước khi sửa page 8KB ngẫu nhiên.", "analogy": "Ghi nhanh vào sổ tay ở quầy thu ngân trước khi sắp xếp hàng vào kho.", "one_liner": "WAL biến random I/O thành sequential I/O và đảm bảo crash recovery."},
		{"id": "pgs3", "title": "PgBouncer Transaction Mode", "core": "Mượn backend connection chỉ trong 1 transaction rồi trả về pool.", "analogy": "Nhiều khách dùng chung 20 bàn ăn theo lượt thay vì mỗi khách giữ 1 bàn cả ngày.", "one_liner": "Process-per-connection tốn RAM nên production luôn đặt PgBouncer ở transaction pooling."},
		{"id": "pgs4", "title": "Covering Index (INCLUDE)", "core": "Kèm thêm cột trả về ngay trong lá B-Tree để Index-Only Scan.", "analogy": "Mục lục sách ghi luôn số điện thoại nên không cần lật tới trang nội dung.", "one_liner": "Dùng INCLUDE để đạt Index-Only Scan, bỏ qua bước đọc Heap."},
		{"id": "pgs5", "title": "SKIP LOCKED", "core": "Worker lấy các dòng chưa bị khoá, bỏ qua dòng worker khác đang giữ.", "analogy": "Nhiều nhân viên bốc đơn trên băng chuyền: ai thấy đơn trống thì lấy, không đứng chờ.", "one_liner": "SELECT FOR UPDATE SKIP LOCKED xử lý job queue trên Postgres không bị lock contention."},
		{"id": "pgs6", "title": "Keyset vs OFFSET", "core": "OFFSET N vẫn quét đủ N dòng rồi bỏ; Keyset nhảy thẳng bằng Index.", "analogy": "Lật từng trang 1..1000 vs mở thẳng chương có đánh dấu trang.", "one_liner": "Trang sâu dùng WHERE (created_at, id) < (...) để tránh O(N) scan."},
		{"id": "pgs7", "title": "NOT VALID + VALIDATE", "core": "Thêm constraint NOT VALID chỉ khoá metadata ~2ms, rồi VALIDATE không chặn đọc/ghi.", "analogy": "Dán biển 'kiểm tra xe mới vào cổng' ngay lập tức rồi mới đi rà xe đang đỗ trong bãi.", "one_liner": "Không bao giờ ADD CHECK/FK trực tiếp trên bảng lớn production; luôn đi 2 bước NOT VALID -> VALIDATE."},
		{"id": "pgs8", "title": "HOT Update (Heap-Only Tuple)", "core": "Nếu UPDATE không sửa cột nằm trong Index và còn chỗ trong page, Postgres khỏi cần cập nhật Index!", "analogy": "Đổi nội dung trang sách nhưng số trang không đổi nên khỏi sửa Mục lục.", "one_liner": "Giảm Index thừa giúp kích hoạt HOT update, tăng mạnh throughput ghi."},
		{"id": "pgs9", "title": "pg_trgm cho ILIKE '%abc%'", "core": "B-Tree bó tay với wildcard ở đầu ('%abc'); pg_trgm + GIN băm 3 ký tự để tìm siêu nhanh.", "analogy": "Thay vì đọc từ đầu tới cuối từng trang sách, tra chỉ mục theo cụm 3 chữ cái.", "one_liner": "Dùng pg_trgm + GIN cho tìm kiếm chứa chuỗi '%...%' trước khi nghĩ tới Elasticsearch."},
		{"id": "pgs10", "title": "EXCLUDE USING gist (tstzrange [))", "core": "Cài btree_gist + tstzrange nửa mở [) + WHERE (status <> 'cancelled') để chặn overlap ngay ở GiST Index mà vẫn cho đặt sát giờ nhau.", "analogy": "Sổ đặt phòng chuẩn UTC tự khoá nét bút nếu khung giờ mới đè lên lịch chưa huỷ, nhưng 10h-11h và 11h-12h vẫn khớp khít.", "one_liner": "Dùng tstzrange [) + btree_gist + partial EXCLUDE USING gist để chống double-booking không lo Race Condition."},
		{"id": "pgs11", "title": "Lock Ordering chống Deadlock", "core": "Sort khoá theo thứ tự tăng dần (SELECT id ... WHERE id = ANY($1) ORDER BY id FOR UPDATE) để Wait-For Graph thành DAG không chu trình.", "analogy": "Hai người cùng qua cầu hẹp: quy ước ai cầm số nhỏ bước lên trước thì không bao giờ đứng đối đầu kẹt cứng.", "one_liner": "Luôn khoá trước bằng CTE ORDER BY id FOR UPDATE thay vì tin vào thứ tự UPDATE ... WHERE id = ANY($1)."},
		{"id": "pgs12", "title": "lock_timeout & NOWAIT vs SKIP LOCKED", "core": "lock_timeout chặn sập dây chuyền khi chờ lock; NOWAIT fail-fast ngay lỗi 55P03 cho API; SKIP LOCKED bỏ qua dòng bận cho worker.", "analogy": "Quán ăn hết bàn: NOWAIT là báo hết bàn ngay để khách đi quán khác, SKIP LOCKED là phục vụ bàn trống kế tiếp, lock_timeout là đứng chờ tối đa 2 giây rồi về.", "one_liner": "Production luôn set SET LOCAL lock_timeout; dùng NOWAIT cho API nhạy độ trễ và SKIP LOCKED cho job queue."},
		{"id": "pgs13", "title": "tsvector Generated Column & GIN vs GiST", "core": "Dùng tsv tsvector GENERATED ALWAYS AS (...) STORED + websearch_to_tsquery + GIN (tra cứu nhanh 3x, chính xác; GiST ghi nhanh hơn nhưng lossy).", "analogy": "GIN là mục lục cuối sách liệt kê chính xác từng trang chứa từ khoá; GiST là bảng phân nhóm chương rộng hơn nên đọc xong phải lật lại kiểm tra.", "one_liner": "Full-Text Search chuẩn Postgres: Generated Stored tsvector + GIN + websearch_to_tsquery để không lo crash syntax."},
		{"id": "pgs14", "title": "ENUM vs TEXT+CHECK vs Lookup Table", "core": "ENUM không xoá giá trị được; TEXT+CHECK đổi rule không lock bằng NOT VALID -> VALIDATE; Lookup Table + FK chứa metadata (label_vi, sort_order, is_active).", "analogy": "ENUM như đúc khuôn bê tông, TEXT+CHECK như bảng nội quy thay được tờ giấy, Lookup Table như danh bạ có kèm tên hiển thị và nút bật/tắt.", "one_liner": "Chọn TEXT+CHECK cho enum kỹ thuật ít đổi và Lookup Table + FK khi cần label_vi, sort_order hoặc is_active."},
		{"id": "pgs15", "title": "Sargable Predicate (Đừng bọc hàm lên cột)", "core": "Viết WHERE created_at >= '2026-01-01' AND created_at < '2026-02-01' thay vì WHERE DATE(created_at) = ... để B-Tree dùng được Index Range Scan.", "analogy": "Tra từ điển theo chữ cái đầu 'A' (Sargable) nhanh hơn nhiều việc đọc từng từ để đếm xem từ nào có đúng 5 chữ cái.", "one_liner": "Giữ nguyên cột index một mình một vế; mọi phép tính/ép kiểu phải đẩy sang vế hằng số."},
		{"id": "pgs16", "title": "Prepared Statement Generic Plan Trap", "core": "5 lần đầu Postgres tạo Custom Plan theo tham số; từ lần 6 nếu chi phí tương đương nó chuyển sang Generic Plan -> cột lệch (skewed) dễ bị Seq Scan.", "analogy": "5 lần đầu đi đường tắt riêng cho từng khách, lần thứ 6 tài xế chọn luôn quốc lộ dùng chung dù đang chở đơn hẻm nhỏ.", "one_liner": "Với cột dữ liệu lệch nặng (99% PAID, 0.1% FAILED), dùng Partial Index hoặc plan_cache_mode = force_custom_plan."},
		{"id": "pgs17", "title": "Atomic UPDATE chống Oversell", "core": "Gộp kiểm tra và trừ vào 1 lệnh: UPDATE inventory SET qty = qty - $2 WHERE id = $1 AND qty >= $2 RETURNING qty (kèm CHECK qty >= 0).", "analogy": "Thay vì hỏi thủ kho còn hàng không rồi mới chạy ra lấy, đưa phiếu ghi thẳng 'nếu còn đủ N cái thì trừ luôn và báo số dư'.", "one_liner": "Tuyệt đối không SELECT qty rồi UPDATE ở Read Committed; dùng Atomic UPDATE ... WHERE qty >= $2 RETURNING."},
	],
	"twists": [
		{
			"id": "tw_pg1",
			"topic": "MVCC & Vacuum",
			"scenario": "Sau khi xoá 10 triệu dòng cũ bằng DELETE, query SELECT đơn giản vẫn chậm gấp 5 lần và kích thước bảng trên ổ đĩa không giảm!",
			"options": [
				"Dead tuples gây Table Bloat; chạy VACUUM (hoặc pg_repack để trả đĩa) và cân nhắc Partitioning để DROP theo tháng",
				"Index trên bảng bị corrupt sau lệnh DELETE hàng loạt nên cần REINDEX, sau đó kích thước bảng sẽ tự về mức cũ",
				"Cache shared_buffers còn chứa nhiều page của các dòng đã xoá, khởi động lại Postgres để làm sạch cache là hết chậm",
				"Thống kê pg_statistic đã bị xoá cùng các dòng bị DELETE, chạy ANALYZE thì kích thước bảng trên đĩa sẽ giảm theo",
			],
			"answer": 0,
			"why": "DELETE chỉ đánh dấu xmax chứ không trả dung lượng cho OS ngay; nếu lượng dead tuple lớn, index/heap bị loãng (bloat). VACUUM thường chỉ tái sử dụng chỗ trống trong file, muốn trả đĩa phải pg_repack/VACUUM FULL (khoá nặng).",
			"interview_say": "Do MVCC để lại dead tuples gây bloat; ngắn hạn chạy VACUUM/pg_repack, dài hạn dùng Range Partitioning để DROP PARTITION tức thì.",
		},
		{
			"id": "tw_pg2",
			"topic": "Scale, Replication & HA",
			"scenario": "Đột ngột CPU DB bình thường nhưng toàn bộ API báo lỗi 'sorry, too many clients already' khi traffic tăng vọt.",
			"options": [
				"Chạm trần max_connections vì mỗi pod mở pool riêng; đặt PgBouncer Transaction Pooling và giới hạn pool theo service",
				"Autovacuum workers chiếm hết slot kết nối khi traffic tăng; giảm autovacuum_max_workers về 1 để nhường chỗ cho app",
				"CPU còn thấp nên chỉ cần tăng max_connections lên 5.000, vì mỗi connection Postgres chỉ tốn vài KB RAM",
				"Thiếu index trên bảng users khiến mỗi request giữ connection lâu hơn; thêm B-Tree index là hết lỗi",
			],
			"answer": 0,
			"why": "Mỗi pod/container mở pool riêng vượt quá max_connections của Postgres; PgBouncer gom hàng nghìn client vào vài chục backend process. Mỗi connection là 1 OS process tốn khoảng vài MB RAM nên không thể tăng vô hạn.",
			"interview_say": "Dùng PgBouncer transaction pooling để multiplex kết nối và giới hạn pool mỗi service.",
		},
		{
			"id": "tw_pg3",
			"topic": "Scale, Replication & HA",
			"scenario": "User vừa cập nhật avatar xong (POST /profile) nhưng F5 trang lại thấy ảnh cũ trong 1 giây đầu.",
			"options": [
				"Replication lag trên Async Read Replica; route read-after-write về Primary (hoặc session pinning, hoặc chờ LSN)",
				"WAL của Primary chưa flush xuống đĩa nên bản ghi mới còn nằm trong RAM; cần bật fsync và full_page_writes cho an toàn",
				"B-Tree index trên bảng profiles bị hỏng nên SELECT trả bản cũ; cần REINDEX CONCURRENTLY để sửa",
				"Deadlock giữa SELECT và UPDATE khiến SELECT đọc bản cũ; tăng deadlock_timeout để Postgres chờ lâu hơn",
			],
			"answer": 0,
			"why": "Ghi vào Primary nhưng lệnh GET kế tiếp đọc từ Async Read Replica chưa kịp replay WAL. Commit đã trả về nghĩa là WAL trên Primary đã flush, và SELECT không bị deadlock với UPDATE nhờ MVCC.",
			"interview_say": "Áp dụng read-your-own-writes: các request ngay sau mutation trong N giây đọc từ Primary.",
		},
		{
			"id": "tw_pg4",
			"topic": "Index & Query Plan",
			"scenario": "EXPLAIN ANALYZE cho thấy ước lượng rows=5 nhưng actual rows=800.000 nên Postgres chọn Nested Loop chạy mất 12 giây.",
			"options": [
				"Thống kê pg_statistic bị cũ; chạy ANALYZE và dùng CREATE STATISTICS nếu hai cột phụ thuộc nhau",
				"Planner chọn Nested Loop vì enable_hashjoin đang bật; tắt Hash Join cho toàn server để ép dùng Merge Join",
				"work_mem quá nhỏ nên Postgres không thể dùng Hash Join; tăng work_mem lên 4GB ở cấp toàn cục để sửa ước lượng",
				"Thiếu VACUUM FULL nên Heap còn nhiều dead tuples làm lệch actual rows; chạy lệnh này ngay trong giờ cao điểm",
			],
			"answer": 0,
			"why": "Planner dựa vào pg_statistic; sai lệch số dòng làm chọn nhầm Nested Loop thay vì Hash Join. Chỉnh work_mem hay tắt thuật toán chỉ che triệu chứng, không sửa ước lượng sai.",
			"interview_say": "Chạy ANALYZE cập nhật histogram, hoặc tạo Extended Statistics nếu 2 cột phụ thuộc nhau.",
		},
		{
			"id": "tw_pg5",
			"topic": "Migration, Ops & Outbox/CDC",
			"scenario": "Bạn chạy ALTER TABLE orders ADD CONSTRAINT fk_user FOREIGN KEY (user_id) REFERENCES users(id) trên bảng 80 triệu dòng giờ cao điểm -> toàn bộ checkout đứng hình!",
			"options": [
				"Cancel lệnh ngay, thêm FK NOT VALID (lock ngắn) rồi VALIDATE CONSTRAINT (không chặn INSERT/UPDATE), kèm lock_timeout",
				"Giữ nguyên lệnh đang chạy và tăng work_mem lên 4GB để bước quét kiểm tra khoá ngoại xong nhanh hơn, giảm thời gian giữ khoá",
				"Chạy VACUUM FULL orders trước để bảng gọn lại, rồi thêm FK trực tiếp vì lần quét sau sẽ nhanh hơn nhiều",
				"Tắt WAL tạm thời bằng ALTER TABLE orders SET UNLOGGED để giảm thời gian giữ khoá trong lúc thêm FK",
			],
			"answer": 0,
			"why": "ADD CONSTRAINT mặc định giữ ShareRowExclusive/AccessExclusive và quét toàn bảng; NOT VALID + VALIDATE tách pha kiểm tra dữ liệu cũ ra khỏi lock ghi. SET UNLOGGED còn viết lại cả bảng và làm bảng mất khi crash.",
			"interview_say": "Với Senior migration 0-downtime, mọi CHECK/FK constraint trên bảng lớn phải đi qua NOT VALID + VALIDATE CONSTRAINT kèm lock_timeout.",
		},
		{
			"id": "tw_pg6",
			"topic": "Schema, Constraint & Types",
			"scenario": "Hệ thống đặt phòng họp thi thoảng bị 2 nhân viên đặt trùng cùng 1 phòng vào cùng khung giờ khi bấm nút cùng mili-giây!",
			"options": [
				"Dùng cột tstzrange + EXCLUDE USING gist (room_id WITH =, during WITH &&) kèm btree_gist để chặn trùng ngay ở DB",
				"Thêm B-Tree UNIQUE trên (room_id, start_at, end_at) vì hai đơn trùng khung giờ sẽ vi phạm unique",
				"Bọc SELECT COUNT(*) kiểm tra trùng và INSERT trong một transaction mức Read Committed là đủ chặn race",
				"Đổi cột thời gian từ TIMESTAMPTZ sang VARCHAR để so sánh chuỗi chính xác đến từng mili-giây",
			],
			"answer": 0,
			"why": "B-Tree/UNIQUE chỉ bắt trùng giá trị y hệt, không chặn khoảng giao nhau một phần (10-12h vs 11-13h). Kiểm tra rồi ghi ở Read Committed dính race. GiST + EXCLUDE chặn overlap nguyên tử ở tầng DB.",
			"interview_say": "Dùng Postgres Range Type (tstzrange) kết hợp EXCLUDE USING gist với toán tử && để loại bỏ hoàn toàn double-booking.",
		},
		{
			"id": "tw_pg7",
			"topic": "Search & JSONB",
			"scenario": "Chức năng tìm kiếm `WHERE email ILIKE '%nguyen%'` trên bảng 5 triệu user chạy mất 3.5 giây dù đã có B-Tree index trên cột email!",
			"options": [
				"B-Tree không dùng được cho wildcard đầu '%'; cài pg_trgm và tạo GIN index với gin_trgm_ops",
				"Tăng random_page_cost lên 10 để planner ưu tiên B-Tree index hiện có cho điều kiện '%nguyen%'",
				"Cột email là VARCHAR nên không khớp ILIKE; đổi kiểu cột sang TEXT rồi ANALYZE là planner dùng lại B-Tree",
				"B-Tree bị phình sau nhiều lần UPDATE; chạy VACUUM FULL users mỗi đêm sẽ đưa thời gian về mili-giây",
			],
			"answer": 0,
			"why": "B-Tree sắp xếp từ trái sang phải nên chỉ hỗ trợ tiền tố ('nguyen%'), không hỗ trợ '%nguyen%'. Extension pg_trgm tách trigram kết hợp GIN xử lý rất nhanh; chỉnh chi phí planner không biến index không dùng được thành dùng được.",
			"interview_say": "Bật pg_trgm + GIN (gin_trgm_ops) để tăng tốc ILIKE '%...%' ngay trên Postgres mà chưa cần dựng Elasticsearch.",
		},
		{
			"id": "tw_pg8",
			"topic": "Transaction, Isolation & Lock",
			"scenario": "ALTER TABLE orders ADD COLUMN chỉ mất vài ms khi test, nhưng lúc deploy toàn bộ API timeout 30 giây rồi tự hồi phục. pg_stat_activity cho thấy lệnh ALTER đang chờ lock.",
			"options": [
				"ALTER xếp sau một transaction dài và chặn mọi query đến sau; tìm blocker bằng pg_blocking_pids, đặt lock_timeout ngắn rồi retry",
				"ALTER và các SELECT bị deadlock với nhau vì cùng khoá bảng orders; chỉnh deadlock_timeout xuống 100ms để Postgres huỷ sớm hơn",
				"ADD COLUMN luôn phải viết lại toàn bộ bảng nên đứng yên khoảng 30 giây; thêm cột kèm DEFAULT là hết, không cần đổi cách deploy",
				"Autovacuum giữ ShareUpdateExclusive trên bảng nên ALTER phải chờ nó xong; tắt Autovacuum trên toàn hệ thống mỗi lần deploy",
			],
			"answer": 0,
			"why": "Hàng đợi lock là FIFO: lock request đang chờ chặn luôn các request đến sau dù chúng chỉ là SELECT. Thủ phạm là transaction dài đang giữ ACCESS SHARE. Đây không phải deadlock (không có vòng chờ), và ADD COLUMN thường chỉ đổi metadata.",
			"interview_say": "Đặt SET lock_timeout ngắn cho migration và retry nhiều lần; tìm blocker bằng pg_blocking_pids; tránh chạy khi có transaction dài.",
		},
		{
			"id": "tw_pg9",
			"topic": "MVCC & Vacuum",
			"scenario": "Bảng events 20GB phình thêm dù autovacuum chạy; pg_stat_activity có 1 session 'idle in transaction' từ 6 tiếng trước do service export gọi API ngoài khi vẫn giữ transaction.",
			"options": [
				"Session đó ghim xmin horizon nên vacuum không dọn được dead tuples; terminate nó và đặt idle_in_transaction_session_timeout",
				"Session đó giữ lock chặn Autovacuum chạy trên bảng events; tăng autovacuum_max_workers lên 10 để có thêm worker dọn song song",
				"Session đó chiếm WAL buffer nên Checkpointer không flush được dirty page; chạy CHECKPOINT thủ công mỗi giờ để dọn",
				"Chạy VACUUM FULL events ngay vì dead tuples bị ghim sẽ được VACUUM FULL dọn dù transaction cũ vẫn còn mở trên đó",
			],
			"answer": 0,
			"why": "Autovacuum vẫn chạy nhưng không xoá được tuple mà snapshot cũ còn có thể thấy; bloat tích luỹ trên mọi bảng, không riêng events. VACUUM FULL cũng không xoá được các tuple đó và còn giữ ACCESS EXCLUSIVE.",
			"interview_say": "Tìm session bằng backend_xmin/xact_start, kill, rồi đặt idle_in_transaction_session_timeout để không lặp lại.",
		},
		{
			"id": "tw_pg10",
			"topic": "Migration, Ops & Outbox/CDC",
			"scenario": "Đĩa Primary đầy 95% do thư mục pg_wal phình hàng trăm GB sau khi team data tắt Debezium connector mà quên dọn.",
			"options": [
				"Slot logical không còn consumer vẫn giữ restart_lsn nên WAL không được tái chế; xoá slot thừa và đặt max_slot_wal_keep_size (PG 13+)",
				"archive_command thất bại liên tục nên WAL không bị xoá khỏi pg_wal; tăng wal_keep_size lên 500GB để có đủ chỗ lưu trước khi đĩa đầy hẳn",
				"Checkpointer chạy quá thưa nên WAL cũ tồn đọng; giảm checkpoint_timeout xuống 1 phút để WAL cũ được xoá ngay lập tức",
				"Autovacuum sinh quá nhiều WAL làm đầy pg_wal; tắt Autovacuum trên toàn cluster cho tới khi đĩa còn trống chỗ trở lại",
			],
			"answer": 0,
			"why": "Replication slot bắt Postgres giữ lại mọi WAL từ restart_lsn dù consumer đã chết, cho tới khi đĩa đầy. Xoá slot (pg_drop_replication_slot) nhả WAL; max_slot_wal_keep_size giới hạn mức giữ (đổi lại slot có thể bị mất). Tăng wal_keep_size chỉ làm đĩa đầy nhanh hơn.",
			"interview_say": "Giám sát lag/size của pg_replication_slots, alert khi slot inactive, và đặt max_slot_wal_keep_size để một consumer chết không làm sập Primary.",
		},
		{
			"id": "tw_pg11",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"scenario": "Hàng đợi jobs dùng 'SELECT ... WHERE status = 'NEW' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED'. Sau vài tuần mỗi lần poll chậm dần từ 1ms lên 200ms dù chỉ dưới 5.000 job NEW và đã có index (status, id).",
			"options": [
				"Dead tuples của job cũ khiến scan index phải bước qua nhiều entry chết; dùng Partial Index WHERE status = 'NEW', dọn job cũ và tuning autovacuum",
				"SKIP LOCKED lưu danh sách các dòng bị khoá trong bộ nhớ của từng worker và danh sách này phình dần theo thời gian chạy; restart worker định kỳ để reset",
				"Index (status, id) sai thứ tự cột nên scan phải đi qua nhiều entry không liên quan; đổi thành (id, status) sẽ cho thời gian ổn định",
				"work_mem quá nhỏ nên ORDER BY id phải sort trên đĩa mỗi lần poll; tăng work_mem lên 1GB ở cấp toàn cục để hết chậm",
			],
			"answer": 0,
			"why": "Queue table bị UPDATE/DELETE liên tục sinh dead tuple; index scan từ đầu phải bước qua nhiều entry chết trước khi tới job còn sống nếu vacuum chạy không kịp. Giữ index nhỏ bằng Partial Index, xoá/partition dữ liệu cũ và autovacuum aggressive cho bảng này.",
			"interview_say": "Bảng queue cần vacuum tuning riêng, partial index theo status và retention; nếu tải cao hơn thì chuyển sang broker chuyên dụng.",
		},
		{
			"id": "tw_pg12",
			"topic": "Index & Query Plan",
			"scenario": "Trang danh sách đơn của một tenant: 'WHERE tenant_id = 7 ORDER BY created_at DESC LIMIT 20' chạy 2 giây, chỉ có index riêng lẻ trên created_at và trên tenant_id. EXPLAIN cho thấy Index Scan Backward trên created_at với 'Rows Removed by Filter' rất lớn.",
			"options": [
				"Planner đi ngược index created_at và lọc theo tenant nên phải bỏ qua rất nhiều dòng; tạo composite index (tenant_id, created_at DESC)",
				"Cần BRIN index trên created_at để Postgres bỏ qua các khối trang thuộc tenant khác khi quét theo thứ tự thời gian của đơn",
				"Tăng default_statistics_target lên 10000 để planner có thống kê chi tiết hơn và chọn Bitmap AND giữa hai index đơn lẻ thay vì đi ngược index created_at",
				"Chạy CLUSTER orders USING idx_created_at mỗi đêm để các dòng cùng tenant nằm gần nhau trên đĩa và scan nhanh hơn nhiều",
			],
			"answer": 0,
			"why": "Với ORDER BY ... LIMIT nhỏ, planner ưu tiên đi theo thứ tự index để khỏi sort; nhưng tenant nhỏ nằm rải rác nên phải đọc rất nhiều dòng của người khác. Composite (tenant_id, created_at DESC) vừa lọc đẳng thức vừa giữ sẵn thứ tự sắp xếp, chỉ cần đọc đúng 20 entry.",
			"interview_say": "Quy tắc Equality trước, Sort/Range sau: composite index (tenant_id, created_at DESC) rồi kiểm tra lại bằng EXPLAIN (ANALYZE, BUFFERS).",
		},
		{
			"id": "tw_pg13",
			"topic": "Scale, Replication & HA",
			"scenario": "Báo cáo cuối tháng chạy 8 phút trên hot standby thì bị huỷ với 'ERROR: canceling statement due to conflict with recovery'; trên Primary thì chạy ổn.",
			"options": [
				"Replay WAL xung đột với query dài; tăng max_standby_streaming_delay, hoặc bật hot_standby_feedback (đổi lại bloat Primary), hoặc dùng replica riêng",
				"Replica hết slot max_connections nên huỷ bớt các query chạy lâu để nhường chỗ cho kết nối mới; tăng max_connections trên replica là hết lỗi hoàn toàn",
				"Query bị huỷ vì statement_timeout của Primary được replicate sang replica cùng WAL; đặt lại timeout trên Primary để hết lỗi",
				"Replica đang ở chế độ synchronous nên mọi query dài sẽ bị huỷ để không làm chậm commit; chuyển sang asynchronous",
			],
			"answer": 0,
			"why": "Replay WAL phải áp dụng việc xoá dòng từ Primary; nếu query trên replica còn cần dòng đó, Postgres chờ tới max_standby_streaming_delay (mặc định 30s) rồi huỷ query. Mỗi lựa chọn đều có giá: replica lag, hoặc bloat ở Primary, hoặc phải thêm hạ tầng.",
			"interview_say": "Tách replica riêng cho OLAP với max_standby_streaming_delay lớn; hot_standby_feedback chỉ bật khi chấp nhận bloat ở Primary.",
		},
		{
			"id": "tw_pg14",
			"topic": "Search & JSONB",
			"scenario": "Bảng profiles 10 triệu dòng có cột JSONB data và GIN index mặc định, nhưng WHERE data->>'email' = 'a@b.com' vẫn Seq Scan 4 giây.",
			"options": [
				"GIN jsonb_ops không hỗ trợ so sánh bằng trên ->>; tạo B-Tree expression index trên ((data->>'email')) hoặc viết lại bằng toán tử @>",
				"GIN chỉ hoạt động sau khi chạy REINDEX vì index được tạo trước khi dữ liệu có key email nên chưa nhận key này; chạy lại REINDEX CONCURRENTLY là xong",
				"Toán tử ->> trả về TEXT nên phải đổi cột sang kiểu JSON thường (không phải JSONB) để index được dùng cho so sánh chuỗi",
				"Cần tăng gin_pending_list_limit lên 1GB để GIN gộp hết key email vào cấu trúc index chính thay vì pending list",
			],
			"answer": 0,
			"why": "Index GIN trên JSONB trả lời các toán tử containment/existence (@>, ?, ...), không trả lời 'giá trị tại đường dẫn X bằng Y'. Với một trường hay lọc, B-Tree expression index nhỏ và nhanh hơn; hoặc dùng @> để GIN hỗ trợ.",
			"interview_say": "Tra cứu theo một field cố định: expression index trên (data->>'field') hoặc tách thành cột thật; GIN dành cho containment và key existence.",
		},
	],
	"deeps": [
		{
			"id": "pgd1",
			"topic": "Index & Query Plan",
			"level": "mid",
			"title": "Case Study: Tối ưu truy vấn chậm từ 4.2s xuống vài ms bằng EXPLAIN (ANALYZE, BUFFERS)",
			"sections": [
				("1. Bối cảnh & triệu chứng", "Endpoint lấy 20 đơn PAID mới nhất của một user chạy trên bảng orders khoảng 30 triệu dòng. Số liệu minh hoạ của case: p95 tăng lên ~4.2s, nhưng chỉ chậm với user có nhiều đơn; CPU DB bình thường, I/O đọc tăng. pg_stat_statements xếp câu này đầu bảng total_exec_time. Bảng hiện chỉ có index trên (created_at). Câu truy vấn: SELECT id, total_amount, created_at FROM orders WHERE user_id = $1 AND status = 'PAID' ORDER BY created_at DESC LIMIT 20."),
				("2. Chẩn đoán: đọc gì, lệnh nào", "Bước 1: lấy đúng câu và tham số thật từ pg_stat_statements/log (log_min_duration_statement hoặc auto_explain). Bước 2: chạy EXPLAIN (ANALYZE, BUFFERS) với tham số của user chậm. Đọc theo thứ tự: node ngoài cùng là Index Scan Backward trên idx_created_at hay Seq Scan; dòng 'Rows Removed by Filter' lớn; Buffers shared read cao (đọc đĩa); có 'Sort Method: external merge Disk' nếu sort tràn work_mem; so estimated với actual rows để loại trừ thống kê cũ. Kết quả điển hình: planner đi ngược index created_at rồi lọc từng dòng theo user_id và status, hoặc rơi về Seq Scan rồi sort."),
				("3. Nguyên nhân gốc (cơ chế)", "Index (created_at) không biết gì về user_id và status. Để lấy 20 dòng đúng của user, Postgres phải duyệt theo thời gian giảm dần và nhảy xuống Heap cho từng dòng của MỌI user rồi mới lọc: mỗi lần nhảy là một random read, nên số buffer đọc tỉ lệ với số dòng bị loại chứ không phải 20. Nếu planner chọn Seq Scan + Sort thì còn phải đọc cả bảng và sort ngoài đĩa khi vượt work_mem. Gốc rễ là thiếu index khớp mẫu truy vấn: điều kiện bằng (user_id, status) phải đứng trước, cột sắp xếp (created_at) đứng sau."),
				("4. Phương án A/B/C kèm trade-off", "A) Index composite (user_id, created_at DESC): đơn giản, dùng chung cho nhiều trạng thái, nhưng vẫn phải lọc status trong index/Heap và có thể phải xuống Heap lấy total_amount. B) Partial composite WHERE status = 'PAID' kèm INCLUDE (total_amount): index nhỏ hơn hẳn, đọc đúng 20 entry và có thể Index-Only Scan; đổi lại chỉ phục vụ đúng predicate PAID, và vì total_amount nằm trong index nên UPDATE cột đó không còn là HOT update. C) Tăng work_mem, thêm RAM hoặc cache Redis: che triệu chứng, work_mem toàn cục còn có nguy cơ OOM (mỗi Sort/Hash mỗi query đều dùng riêng). Ngoài ra đổi OFFSET sang keyset để trang sâu không chậm dần."),
				("5. Cách làm được chọn & vì sao", "Chọn B vì truy vấn nóng, đúng 1 mẫu và luôn có status = 'PAID' viết bằng hằng số (partial index chỉ được dùng khi planner chứng minh được predicate từ câu WHERE; với tham số bind có thể không dùng được). Quy tắc: Equality trước, Range/Sort sau, cột chỉ để SELECT đưa vào INCLUDE. Để keyset ổn định khi nhiều đơn trùng created_at, key index nên có thêm id (user_id, created_at DESC, id DESC) và câu truy vấn dùng so sánh hàng (created_at, id) < ($2, $3). Chi phí chấp nhận: thêm một index nhỏ trên đường ghi của đơn PAID."),
				("6. Rollout, rollback, đo lại", "Tạo bằng CREATE INDEX CONCURRENTLY vào giờ thấp điểm: không chặn ghi nhưng quét bảng 2 lần và chậm hơn; theo dõi pg_stat_progress_create_index. Nếu bị huỷ hoặc lỗi, index còn lại ở trạng thái INVALID (pg_index.indisvalid = false): phải DROP INDEX CONCURRENTLY rồi tạo lại. Sau khi xong chạy ANALYZE, so EXPLAIN (ANALYZE, BUFFERS) trước/sau: mong đợi Index Scan/Index Only Scan, Buffers giảm từ hàng chục nghìn xuống vài chục, Heap Fetches thấp khi Visibility Map tốt. Theo dõi pg_stat_user_indexes.idx_scan để chắc index được dùng. Rollback đơn giản: DROP INDEX CONCURRENTLY."),
				("7. Bài học & bẫy khi phỏng vấn", "1) Luôn đọc EXPLAIN (ANALYZE, BUFFERS) trên tham số thật, không đoán. 2) Thứ tự cột composite quyết định index có dùng được không. 3) Partial index cần predicate khớp, tránh bind parameter cho cột lọc. 4) Mọi index mới có giá: chi phí ghi, RAM, và có thể chặn HOT. 5) Không chữa bằng work_mem toàn cục. 6) Trên production luôn dùng CONCURRENTLY và nhớ dọn index INVALID."),
			],
			"diagram": "Trước (idx created_at):\n  Index duyệt ngược ──▶ Heap (random read)\n       │ lọc user_id/status, bỏ gần hết dòng\n       ▼\n  Rows Removed by Filter = RẤT LỚN (chậm)\n\nSau (partial composite):\n  idx (user_id, created_at DESC) WHERE PAID\n       └─ đọc đúng 20 entry ──▶ trả kết quả",
			"code": "CREATE INDEX CONCURRENTLY idx_orders_user_paid\nON orders (user_id, created_at DESC) INCLUDE (total_amount)\nWHERE status = 'PAID';\n\nEXPLAIN (ANALYZE, BUFFERS)\nSELECT id, total_amount, created_at FROM orders\nWHERE user_id = 42 AND status = 'PAID'\nORDER BY created_at DESC LIMIT 20;",
			"qa_q": "Tại sao phải thêm CONCURRENTLY khi tạo index trên production, và có rủi ro gì?",
			"qa_a": "CREATE INDEX thường giữ ShareLock chặn mọi INSERT/UPDATE/DELETE suốt thời gian dựng. CONCURRENTLY chỉ giữ ShareUpdateExclusiveLock nên ghi vẫn chạy, đổi lại chậm hơn (quét bảng 2 lần), không chạy được trong transaction block, và nếu lỗi/bị huỷ sẽ để lại index INVALID phải DROP INDEX CONCURRENTLY rồi tạo lại.",
		},
		{
			"id": "pgd2",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"level": "adv",
			"title": "Case Study: Thiết kế trừ tồn kho Flash Sale không âm & không Deadlock",
			"sections": [
				("1. Bối cảnh & triệu chứng", "Flash sale mở bán vài trăm sản phẩm, hàng nghìn request mỗi giây dồn vào cùng vài dòng inventory. Triệu chứng sau đợt đầu: số đơn thành công lớn hơn tồn kho thật (tồn kho âm) và log Postgres xuất hiện 'deadlock detected' ở các đơn có nhiều SKU. Số liệu minh hoạ, không phải đo thật: vài đơn bán vượt tồn trên mỗi sản phẩm hot."),
				("2. Chẩn đoán", "Đối chiếu số đơn PAID với tồn kho ban đầu theo từng SKU để xác nhận oversell. Đọc code đường trừ kho: mẫu SELECT stock -> kiểm tra ở app -> UPDATE stock = stock - qty là dấu hiệu check-then-act. Xem log deadlock (có danh sách process và câu lệnh) và pg_stat_database.deadlocks; xem pg_stat_activity (wait_event_type = Lock) để thấy hàng đợi chờ row lock. Tái hiện bằng 2 session psql hoặc pgbench với script tùy chỉnh."),
				("3. Nguyên nhân gốc", "Ở Read Committed mỗi câu lệnh có snapshot riêng: hai request cùng SELECT thấy stock = 1, cùng kiểm tra đủ hàng rồi cùng UPDATE, row lock chỉ xuất hiện ở bước UPDATE nên không ngăn được quyết định sai đã đưa ra từ trước. Còn deadlock xảy ra khi đơn A khoá SKU 1 rồi xin SKU 2 trong khi đơn B khoá SKU 2 rồi xin SKU 1 (circular wait), vì giỏ hàng được xử lý theo thứ tự client gửi lên."),
				("4. Phương án A/B/C kèm trade-off", "A) Atomic UPDATE: UPDATE items SET stock = stock - $1 WHERE id = $2 AND stock >= $1 RETURNING stock; một lệnh, throughput tốt, 0 dòng nghĩa là hết hàng. B) Pessimistic: SELECT ... FOR UPDATE rồi kiểm tra và UPDATE; chắc chắn nhưng giữ lock lâu hơn và dễ deadlock nếu khác thứ tự. C) Optimistic với cột version: không giữ lock nhưng retry nhiều khi tranh chấp cao. D) SERIALIZABLE: đúng nhưng tỉ lệ lỗi 40001 và retry lớn dưới tải flash sale. E) Với một SKU cực hot, mọi cách trên đều tuần tự hoá qua 1 row lock: cần chia bucket hoặc đếm slot ở Redis."),
				("5. Cách làm được chọn & vì sao", "Chọn A làm lõi vì nó biến kiểm tra và trừ thành một thao tác nguyên tử; thêm CHECK (stock >= 0) làm lớp phòng thủ cuối. Với đơn nhiều SKU: sort sku_id tăng dần, khoá bằng CTE SELECT ... ORDER BY id FOR UPDATE rồi mới UPDATE từng dòng với điều kiện đủ hàng; thiếu bất kỳ SKU nào thì ROLLBACK cả đơn. Đặt idempotency key (order_id) vào bảng reservation với UNIQUE/ON CONFLICT DO NOTHING trong cùng transaction để client retry không trừ kho hai lần. Đặt lock_timeout ngắn và retry có giới hạn."),
				("6. Rollout, rollback, đo lại", "Thêm CHECK bằng NOT VALID rồi VALIDATE CONSTRAINT để không chặn ghi trên bảng đang chạy. Rollout sau feature flag, so sánh tồn kho theo SKU với số đơn PAID. Đo bằng pgbench/k6 trên đúng mẫu hot SKU: theo dõi p99, tỉ lệ 0 dòng (hết hàng) hợp lệ, pg_stat_database.deadlocks (kỳ vọng không tăng), số retry và thời gian chờ lock. Rollback bằng cờ quay về đường cũ; riêng CHECK có thể giữ lại vì chỉ thêm an toàn."),
				("7. Bài học & bẫy khi phỏng vấn", "1) Đừng kiểm tra ở app rồi mới ghi. 2) Isolation cao hơn không thay thế được thiết kế đúng: Serializable tốn retry. 3) Thứ tự khoá cố định phá circular wait, nhưng UPDATE ... WHERE id = ANY($1) không đảm bảo thứ tự khoá nên phải khoá trước bằng CTE có ORDER BY. 4) Isolation không chống request gửi trùng: cần idempotency key. 5) Hot row là giới hạn vật lý của một dòng; Read Replica không giúp vì ghi vẫn về Primary."),
			],
			"diagram": "Sai (check-then-act):\n  A: SELECT stock=1 ─┐\n  B: SELECT stock=1 ─┤ cả hai thấy đủ hàng\n  A: UPDATE -1      ─┤\n  B: UPDATE -1      ─┘ => stock = -1\n\nĐúng (atomic):\n  UPDATE ... WHERE stock >= n RETURNING stock\n  => B thấy stock mới, 0 dòng = hết hàng",
			"code": "-- Một SKU: atomic, không oversell\nUPDATE inventory SET qty = qty - $2\nWHERE sku_id = $1 AND qty >= $2\nRETURNING qty;\n\n-- Lớp phòng thủ cuối + idempotency\nALTER TABLE inventory ADD CONSTRAINT chk_qty_non_neg CHECK (qty >= 0) NOT VALID;\nALTER TABLE inventory VALIDATE CONSTRAINT chk_qty_non_neg;\nINSERT INTO stock_reservations(order_id, sku_id, qty)\nVALUES ($3, $1, $2) ON CONFLICT (order_id, sku_id) DO NOTHING;",
			"qa_q": "Có cần nâng isolation lên Serializable cho Flash Sale không?",
			"qa_a": "Thường không nên: dưới tải lớn tỉ lệ serialization failure (40001) và retry rất cao, làm tăng latency. Atomic UPDATE có điều kiện hoặc khoá dòng theo thứ tự ID cho throughput ổn định hơn; Serializable chỉ hợp khi có ràng buộc đa dòng phức tạp mà không biểu diễn được bằng một lệnh nguyên tử hay constraint.",
		},
	],
	"quizzes": [
		{
			"id": "pgq1",
			"topic": "MVCC & Vacuum",
			"q": "Trong MVCC của Postgres, điều gì xảy ra khi 1 câu lệnh UPDATE chạy?",
			"options": [
				"Đánh dấu xmax trên dòng cũ và chèn một phiên bản dòng mới vào Heap",
				"Ghi đè trực tiếp lên vùng nhớ của dòng cũ sau khi khoá toàn bảng ở mức `ACCESS EXCLUSIVE`",
				"Chỉ sửa trang trong shared_buffers và hoãn ghi WAL cho tới khi Checkpointer chạy",
				"Xoá ngay dòng cũ khỏi file dữ liệu rồi ghi dòng mới vào cùng vị trí để tiết kiệm chỗ",
			],
			"answer": 0,
			"explain": "Postgres không ghi đè tại chỗ; phiên bản cũ trở thành dead tuple chờ Autovacuum dọn. Ghi WAL luôn xảy ra trước khi báo COMMIT, và UPDATE chỉ lấy row lock chứ không khoá cả bảng.",
		},
		{
			"id": "pgq2",
			"topic": "Index & Query Plan",
			"q": "Khi muốn Index-Only Scan không cần chạm vào Heap table, nên dùng gì?",
			"options": [
				"Covering Index với từ khoá INCLUDE (...) cho các cột chỉ cần ở SELECT",
				"Tăng shared_buffers và effective_cache_size để toàn bộ Heap luôn nằm sẵn trong RAM",
				"Tạo Hash Index cho từng cột xuất hiện trong SELECT rồi để planner tự ghép lại",
				"Thêm LIMIT nhỏ và OFFSET 0 vào câu truy vấn để planner bỏ qua bước đọc Heap",
			],
			"answer": 0,
			"explain": "INCLUDE lưu thêm cột phụ ngay trong leaf node của B-Tree giúp trả kết quả trực tiếp từ Index (cần Visibility Map all-visible). Cache RAM chỉ làm đọc Heap nhanh hơn chứ không loại bỏ bước đọc Heap.",
		},
		{
			"id": "pgq3",
			"topic": "Search & JSONB",
			"q": "Loại Index nào phù hợp nhất cho truy vấn JSONB (@>) hoặc Array trong Postgres?",
			"options": [
				"GIN (có thể dùng jsonb_path_ops nếu chỉ cần toán tử @> để index nhỏ hơn)",
				"BRIN, vì nó lưu min/max của từng khối trang nên tìm được key bên trong tài liệu JSONB",
				"B-Tree mặc định trên cột JSONB, vì B-Tree hỗ trợ cả toán tử @> lẫn toán tử ?",
				"Hash Index, vì băm cả tài liệu JSONB cho phép tra cứu theo từng key con trong O(1)",
			],
			"answer": 0,
			"explain": "GIN (Generalized Inverted Index) lập chỉ mục từng key/element bên trong JSONB hoặc Array. BRIN chỉ hợp dữ liệu tương quan vật lý với thứ tự lưu; B-Tree/Hash trên JSONB chỉ hỗ trợ so sánh cả giá trị.",
		},
		{
			"id": "pgq4",
			"topic": "Migration, Ops & Outbox/CDC",
			"q": "Tại sao lệnh CREATE INDEX trên bảng production đang chạy lại rất nguy hiểm nếu thiếu CONCURRENTLY?",
			"options": [
				"Giữ ShareLock nên chặn mọi INSERT/UPDATE/DELETE trên bảng trong suốt thời gian dựng index",
				"Giữ ACCESS EXCLUSIVE nên cả SELECT cũng bị chặn cho tới khi index dựng xong",
				"Tự động tắt Autovacuum trên bảng trong lúc dựng index nên dead tuples tích tụ không kiểm soát",
				"Tự động chạy VACUUM FULL bảng trước khi dựng nên bảng bị khoá và viết lại hoàn toàn",
			],
			"answer": 0,
			"explain": "CREATE INDEX mặc định giữ ShareLock: SELECT vẫn chạy nhưng mọi writer bị chặn đến khi dựng xong. CONCURRENTLY dùng ShareUpdateExclusiveLock, chậm hơn (quét bảng 2 lần) và nếu bị huỷ sẽ để lại index INVALID cần xoá.",
		},
		{
			"id": "pgq5",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"q": "Để xây dựng Worker Queue trên Postgres mà các worker không giành giật cùng 1 row, dùng cú pháp nào?",
			"options": [
				"SELECT ... FOR UPDATE SKIP LOCKED LIMIT n để bỏ qua các dòng worker khác đang giữ",
				"SELECT ... FOR SHARE để các worker cùng đọc job rồi tự phân xử bằng cột status",
				"LOCK TABLE jobs IN ACCESS EXCLUSIVE MODE rồi mỗi worker lần lượt lấy một dòng",
				"Isolation level SERIALIZABLE cho mọi worker, gặp lỗi 40001 thì retry để không trùng job",
			],
			"answer": 0,
			"explain": "SKIP LOCKED bỏ qua các dòng đang bị transaction khác giữ lock nên các worker chạy song song mà không chờ nhau. FOR SHARE vẫn cho nhiều worker cùng nhận một job, còn khoá cả bảng biến queue thành tuần tự.",
		},
		{
			"id": "pgq6",
			"topic": "Index & Query Plan",
			"q": "Vì sao không nên lạm dụng OFFSET 500000 cho phân trang sâu?",
			"options": [
				"Postgres vẫn phải quét và loại bỏ đủ 500.000 dòng đầu trước khi trả 20 dòng cần lấy",
				"OFFSET lớn buộc Postgres khoá bảng ở mức ACCESS EXCLUSIVE suốt lúc đếm vị trí bắt đầu",
				"OFFSET làm planner bỏ qua index trên cột ORDER BY nên luôn phải sort toàn bộ bảng trên đĩa",
				"Mỗi lần gọi OFFSET sinh thêm một transaction ID mới nên làm tăng nguy cơ XID wraparound",
			],
			"answer": 0,
			"explain": "Keyset pagination (WHERE id < last_id LIMIT 20) nhảy thẳng qua B-Tree trong O(log N). OFFSET không khoá bảng và vẫn dùng được index, nhưng chi phí tăng tuyến tính theo số dòng bị bỏ.",
		},
		{
			"id": "pgq7",
			"topic": "Index & Query Plan",
			"q": "Điều gì xảy ra nếu `SELECT * FROM users WHERE id NOT IN (SELECT owner_id FROM tasks)` khi `tasks.owner_id` có 1 giá trị NULL?",
			"options": [
				"Trả về 0 dòng (tập rỗng), vì so sánh với NULL cho kết quả UNKNOWN",
				"Bỏ qua giá trị NULL trong subquery và trả về các user không sở hữu task nào như bình thường",
				"Báo lỗi vì subquery chứa NULL nên Postgres không xác định được kiểu dữ liệu để so sánh",
				"Trả về toàn bộ bảng users, vì điều kiện NOT IN với NULL luôn được coi là TRUE",
			],
			"answer": 0,
			"explain": "Trong logic 3 giá trị SQL, so sánh với NULL ra UNKNOWN nên toàn bộ điều kiện NOT IN không bao giờ TRUE. Hãy dùng NOT EXISTS hoặc lọc owner_id IS NOT NULL trong subquery.",
		},
		{
			"id": "pgq8",
			"topic": "Migration, Ops & Outbox/CDC",
			"q": "Để tránh lỗi Dual-Write giữa Postgres và Kafka khi tạo đơn hàng, pattern chuẩn nhất là gì?",
			"options": [
				"Transactional Outbox: ghi bảng outbox cùng DB transaction rồi CDC/Debezium đẩy sang Kafka",
				"Gọi Kafka producer trước rồi mới BEGIN transaction, nếu DB lỗi thì gửi thêm event bù trừ",
				"Bật acks=all và enable.idempotence=true trên Kafka producer là đủ để DB và Kafka luôn khớp nhau",
				"Chạy cron quét toàn bảng orders mỗi giây rồi publish các dòng mới lên Kafka",
			],
			"answer": 0,
			"explain": "Ghi cùng 1 DB transaction đảm bảo atomicity; Debezium đọc Logical WAL đẩy sang Kafka an toàn (at-least-once nên consumer cần idempotent). Cấu hình producer chỉ chống trùng trong Kafka, không làm hai hệ thống commit nguyên tử.",
		},
		{
			"id": "pgq9",
			"topic": "Migration, Ops & Outbox/CDC",
			"q": "Cách thêm CHECK/FOREIGN KEY constraint trên bảng 100 triệu dòng đang chạy production mà không chặn ghi?",
			"options": [
				"Thêm bằng ADD CONSTRAINT ... NOT VALID rồi chạy VALIDATE CONSTRAINT ở một lệnh riêng sau đó",
				"Chạy ADD CONSTRAINT trực tiếp nhưng đặt statement_timeout thật ngắn để lệnh tự huỷ nếu giữ lock lâu",
				"Chạy VACUUM FULL trước để bảng gọn lại, rồi ADD CONSTRAINT sẽ quét nhanh và nhả lock sớm",
				"Hạ isolation level xuống Read Uncommitted trong lúc ADD CONSTRAINT để không bị chặn bởi các writer",
			],
			"answer": 0,
			"explain": "NOT VALID chỉ khoá metadata tích tắc; VALIDATE CONSTRAINT chỉ dùng ShareUpdateExclusiveLock cho phép đọc/ghi bình thường. VACUUM FULL còn nặng hơn, và Postgres không có Read Uncommitted thật (nó chạy như Read Committed).",
		},
		{
			"id": "pgq10",
			"topic": "Search & JSONB",
			"q": "Extension & Index nào của Postgres giúp tăng tốc câu truy vấn `WHERE name ILIKE '%coffee%'`?",
			"options": [
				"Extension pg_trgm + GIN index dùng gin_trgm_ops trên cột name",
				"B-Tree mặc định trên name kèm text_pattern_ops cho LIKE/ILIKE có wildcard đầu",
				"BRIN index trên cột name để thu hẹp các khối trang cần phải quét khi so khớp chuỗi con",
				"Hash Index trên cột name để so khớp chuỗi con bằng giá trị băm của từng ký tự",
			],
			"answer": 0,
			"explain": "pg_trgm tách chuỗi thành các cụm 3 ký tự (trigram) để GIN index hỗ trợ cả wildcard ở đầu. text_pattern_ops chỉ hỗ trợ tiền tố, Hash chỉ hỗ trợ so sánh bằng nguyên giá trị.",
		},
		{
			"id": "pgq11",
			"topic": "Schema, Constraint & Types",
			"q": "So sánh lưu trữ giữa Postgres và MySQL InnoDB: điểm khác biệt cốt lõi là gì?",
			"options": [
				"Postgres tách riêng Heap Table và Index trỏ qua ctid; InnoDB lưu dữ liệu ngay trong Clustered Index theo PK",
				"Postgres lưu bản cũ của dòng trong Undo Log, còn InnoDB ghi tuple mới và để dead tuple cho VACUUM dọn",
				"Postgres tạo một thread cho mỗi connection nên rẻ hơn, còn InnoDB tạo hẳn một OS process riêng cho mỗi connection",
				"Postgres lưu mọi bảng như một B-Tree theo PK, còn InnoDB lưu dưới dạng Heap file không có thứ tự",
			],
			"answer": 0,
			"explain": "Vì tách Heap + ctid, Secondary Index trong Postgres không bị phình theo kích thước Primary Key như InnoDB. Hai đáp án sai về MVCC/connection bị đảo ngược: Postgres dùng append-only tuple + process-per-connection.",
		},
		{
			"id": "pgq12",
			"topic": "MVCC & Vacuum",
			"q": "Autovacuum chạy liên tục trên bảng lớn nhưng `n_dead_tup` vẫn không giảm. Bạn kiểm tra gì đầu tiên?",
			"options": [
				"backend_xmin/xact_start của transaction cũ nhất, pg_replication_slots và prepared transactions đang ghim xmin horizon",
				"Giá trị shared_buffers, vì Autovacuum cần đọc toàn bộ bảng vào bộ đệm Postgres thì mới dọn được dead tuples",
				"Số lượng index trên bảng, vì Autovacuum chỉ dọn được khi bảng có đúng một index duy nhất",
				"Giá trị max_connections, vì Autovacuum worker chia sẻ chung danh sách slot kết nối với client nên bị tranh chấp khi traffic cao",
			],
			"answer": 0,
			"explain": "VACUUM chỉ xoá được dead tuple mà không snapshot nào còn có thể nhìn thấy. Transaction treo, replication slot (xmin/catalog_xmin), prepared transaction hoặc hot_standby_feedback đều giữ xmin horizon lại, nên vacuum chạy mà không dọn được gì.",
		},
		{
			"id": "pgq13",
			"topic": "MVCC & Vacuum",
			"q": "Bảng hay UPDATE các cột không nằm trong index; vì sao nên đặt fillfactor thấp hơn 100 (ví dụ 80)?",
			"options": [
				"Chừa chỗ trống trong mỗi page để bản mới của dòng nằm cùng page, cho phép HOT update khỏi sửa index",
				"Để Postgres nén dữ liệu mỗi page xuống còn 80% dung lượng, giúp Seq Scan phải đọc ít page hơn trên đĩa",
				"Để VACUUM FULL chạy nhanh hơn vì mỗi page đã được giải phóng sẵn 20% trước khi viết lại bảng",
				"Để tăng số dòng tối đa trên mỗi page nhờ giảm kích thước header của tuple mỗi lần UPDATE",
			],
			"answer": 0,
			"explain": "HOT update cần (1) không đổi cột nào có index và (2) còn chỗ trống trong cùng page. Fillfactor thấp đổi một ít dung lượng lấy ít ghi index, ít bloat hơn. Theo dõi bằng n_tup_hot_upd trong pg_stat_user_tables.",
		},
		{
			"id": "pgq14",
			"topic": "Transaction, Isolation & Lock",
			"q": "Hai transaction cùng chạy `UPDATE accounts SET balance = balance - 100 WHERE id = 1` ở Read Committed. Kết quả?",
			"options": [
				"Tx thứ hai chờ Tx đầu commit rồi tính lại trên phiên bản dòng mới, nên cả hai lần trừ đều được áp dụng",
				"Tx thứ hai dùng balance cũ từ snapshot rồi ghi đè lên kết quả của Tx đầu, nên chỉ một lần trừ còn lại trong bảng",
				"Tx thứ hai bị abort ngay với lỗi 40001 và ứng dụng bắt buộc phải retry cả transaction",
				"Hai UPDATE chạy song song trên hai phiên bản khác nhau của dòng, rồi VACUUM hợp nhất hai kết quả",
			],
			"answer": 0,
			"explain": "Ở Read Committed, UPDATE lấy row lock; bên đến sau chờ rồi đánh giá lại điều kiện WHERE và biểu thức trên phiên bản mới nhất đã commit. Vì vậy `balance = balance - 100` an toàn, khác với đọc ở app rồi ghi giá trị tính sẵn. Lỗi 40001 là hành vi của Repeatable Read/Serializable.",
		},
		{
			"id": "pgq15",
			"topic": "Transaction, Isolation & Lock",
			"q": "Worker khoá dòng bảng `accounts` bằng `SELECT ... FOR UPDATE` thì mọi INSERT vào bảng con `transfers` (FK tới accounts) bị chờ. Cách giảm xung đột mà vẫn sửa được cột không phải key?",
			"options": [
				"Dùng FOR NO KEY UPDATE, mức khoá này không xung đột với FOR KEY SHARE mà kiểm tra FK cần lấy trên dòng cha",
				"Dùng FOR SHARE, mức khoá này cho phép cả đọc lẫn ghi đồng thời trên dòng cha mà không xung đột",
				"Tắt kiểm tra FK bằng SET session_replication_role = replica trong transaction của worker để INSERT bảng con khỏi cần khoá dòng cha",
				"Chuyển sang LOCK TABLE accounts IN ROW EXCLUSIVE MODE vì khoá bảng ở mức này nhẹ hơn khoá dòng",
			],
			"answer": 0,
			"explain": "INSERT vào bảng con lấy FOR KEY SHARE trên dòng cha; FOR UPDATE xung đột với nó, FOR NO KEY UPDATE thì không. FOR SHARE vẫn chặn UPDATE, còn tắt trigger FK qua session_replication_role (cần superuser) làm mất toàn vẹn dữ liệu.",
		},
		{
			"id": "pgq16",
			"topic": "Transaction, Isolation & Lock",
			"q": "Ứng dụng dùng SERIALIZABLE thỉnh thoảng nhận lỗi 40001. Cách xử lý đúng?",
			"options": [
				"Bắt SQLSTATE 40001 (và 40P01) rồi retry toàn bộ transaction từ đầu, có backoff và giới hạn số lần",
				"Bắt lỗi rồi chỉ chạy lại câu lệnh vừa lỗi trong cùng transaction, vì phần trước đó đã được ghi nhận",
				"Hạ xuống Read Committed vĩnh viễn, vì lỗi 40001 chứng tỏ Postgres chưa hỗ trợ Serializable đầy đủ",
				"Tăng deadlock_timeout để SSI có thêm thời gian phát hiện xung đột trước khi quyết định abort",
			],
			"answer": 0,
			"explain": "40001 là tín hiệu thiết kế: SSI huỷ một bên để giữ tính tuần tự. Transaction đã bị abort nên phải chạy lại từ BEGIN, có backoff. Đổi mức cô lập chỉ che lỗi chứ không loại bỏ bất thường như Write Skew.",
		},
		{
			"id": "pgq17",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"q": "Job chạy vài phút, bảng `jobs` dùng làm queue. Thiết kế nào đảm bảo mỗi job chỉ một worker nhận và job không kẹt khi worker crash?",
			"options": [
				"Claim bằng UPDATE ... SET status='RUNNING', locked_at=now() với subquery FOR UPDATE SKIP LOCKED, kèm reaper trả lại job quá hạn",
				"Giữ transaction mở suốt thời gian xử lý với FOR UPDATE SKIP LOCKED, worker crash thì lock tự nhả và job tự về lại hàng đợi",
				"Chỉ SELECT ... WHERE status='NEW' LIMIT 1 rồi UPDATE status='RUNNING' ở câu sau, worker tới sau tự bỏ qua",
				"Dùng pg_advisory_lock(id) cấp session rồi để PgBouncer transaction mode quản lý kết nối của worker, hết job thì tự nhả khoá",
			],
			"answer": 0,
			"explain": "Claim ngắn trong 1 transaction rồi commit, lưu trạng thái + thời điểm để reaper phục hồi job treo. Giữ transaction mở hàng phút ghim xmin (cản vacuum) và chiếm connection. SELECT rồi UPDATE là race; advisory lock cấp session không an toàn với transaction pooling.",
		},
		{
			"id": "pgq18",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"q": "Bộ đếm like của 1 bài viết cực hot (hàng nghìn lượt/giây) dùng `UPDATE posts SET likes = likes + 1` bị nghẽn row lock. Giải pháp phổ biến?",
			"options": [
				"Ghi mỗi lượt like thành một dòng INSERT (hoặc chia counter thành N slot) rồi cộng gộp định kỳ vào dòng tổng",
				"Dùng SELECT likes ... FOR UPDATE SKIP LOCKED để request nào bận thì bỏ qua và không đếm lượt like đó",
				"Nâng isolation lên Repeatable Read để mỗi transaction thao tác trên snapshot riêng nên không tranh chấp dòng",
				"Tăng max_connections và work_mem để nhiều UPDATE cùng chạy trên cùng một dòng mà không phải chờ",
			],
			"answer": 0,
			"explain": "Mọi UPDATE cùng một dòng đều tuần tự hoá qua row lock bất kể isolation level hay RAM. Giảm contention bằng cách phân tán ghi (INSERT-only log, sharded counter) rồi tổng hợp bất đồng bộ, hoặc đếm ở Redis rồi flush theo batch.",
		},
		{
			"id": "pgq19",
			"topic": "Schema, Constraint & Types",
			"q": "Cột `email` cần duy nhất không phân biệt hoa/thường (`An@x.com` trùng `an@x.com`). Cách đúng?",
			"options": [
				"CREATE UNIQUE INDEX ... ON users (lower(email)), hoặc dùng kiểu citext cho cột email",
				"UNIQUE (email) thường, vì Postgres mặc định so sánh chuỗi không phân biệt hoa/thường",
				"CHECK (email = lower(email)) đã đủ để chặn trùng giữa hai dạng viết hoa khác nhau",
				"Kiểm tra bằng SELECT trước khi INSERT ở tầng ứng dụng, vì UNIQUE index không xử lý được chuỗi",
			],
			"answer": 0,
			"explain": "Mặc định collation phân biệt hoa/thường nên UNIQUE (email) cho phép cả hai. Unique expression index trên lower(email) (hoặc citext) chặn trùng ở DB. CHECK chỉ ép lưu chữ thường chứ không chặn trùng; kiểm tra ở app dính race condition.",
		},
		{
			"id": "pgq20",
			"topic": "Schema, Constraint & Types",
			"q": "Chạy `ALTER TABLE orders ADD COLUMN note TEXT DEFAULT 'n/a'` trên bảng 100 triệu dòng với PostgreSQL 11 trở lên. Điều gì xảy ra?",
			"options": [
				"Chỉ đổi metadata nên xong gần như tức thì (default hằng số không rewrite bảng), nhưng vẫn cần ACCESS EXCLUSIVE ngắn",
				"Postgres viết lại toàn bộ bảng 100 triệu dòng để điền giá trị 'n/a' vào từng dòng nên lệnh chạy rất lâu và giữ khoá suốt thời gian đó",
				"Lệnh không chặn gì vì ADD COLUMN chỉ lấy ACCESS SHARE, đọc ghi vẫn chạy bình thường kể cả khi phải chờ",
				"Chỉ nhanh nếu thêm NOT NULL; có DEFAULT mà thiếu NOT NULL thì phải quét toàn bảng để điền giá trị",
			],
			"answer": 0,
			"explain": "Từ PG 11, ADD COLUMN với DEFAULT là hằng số (không volatile) chỉ lưu giá trị trong catalog, không rewrite. Nhưng vẫn xin ACCESS EXCLUSIVE nên nếu xếp sau transaction dài sẽ gây pile-up: luôn đặt lock_timeout. Default volatile (như random()) vẫn phải rewrite.",
		},
		{
			"id": "pgq21",
			"topic": "Search & JSONB",
			"q": "Cột JSONB `data` có GIN index mặc định (jsonb_ops). Truy vấn nào KHÔNG dùng được index này?",
			"options": [
				"WHERE data->>'email' = 'a@b.com'  -- so sánh bằng trên giá trị trích ra bằng ->>",
				"WHERE data @> '{\"status\": \"paid\"}'  -- containment trên toàn tài liệu",
				"WHERE data ? 'coupon'  -- kiểm tra sự tồn tại của key ở cấp cao nhất",
				"WHERE data @> '{\"tags\": [\"vip\"]}'  -- containment với phần tử trong mảng",
			],
			"answer": 0,
			"explain": "GIN jsonb_ops hỗ trợ @>, ?, ?|, ?&. So sánh bằng trên biểu thức data->>'email' cần B-Tree expression index trên ((data->>'email')), hoặc viết lại thành data @> '{\"email\": \"a@b.com\"}'.",
		},
		{
			"id": "pgq22",
			"topic": "Search & JSONB",
			"q": "Sửa 1 field nhỏ trong cột JSONB nặng 50KB (đã bị TOAST) thì Postgres ghi gì?",
			"options": [
				"Tạo tuple mới và ghi lại toàn bộ giá trị JSONB mới (kể cả phần TOAST), làm tăng WAL và bloat",
				"Chỉ ghi phần field thay đổi vào WAL nhờ cơ chế patch của jsonb_set, phần còn lại giữ nguyên",
				"Sửa tại chỗ trong bảng TOAST nên không sinh dead tuple và không tốn thêm WAL cho phần dữ liệu không đổi",
				"Chỉ ghi lại header của tuple, còn dữ liệu TOAST được chia sẻ giữa các phiên bản của dòng",
			],
			"answer": 0,
			"explain": "JSONB là một giá trị nguyên khối: jsonb_set dựng ra giá trị mới rồi ghi cả giá trị đó. Vì vậy field hay đổi nên tách thành cột quan hệ riêng thay vì nằm trong JSONB lớn.",
		},
		{
			"id": "pgq23",
			"topic": "Scale, Replication & HA",
			"q": "Async streaming replica bị chậm. Đo độ trễ replication từ phía Primary bằng gì?",
			"options": [
				"pg_stat_replication (write_lag, flush_lag, replay_lag), hoặc so pg_current_wal_lsn() với pg_last_wal_replay_lsn() trên replica",
				"pg_stat_database.xact_commit của Primary so với số transaction commit trên replica trong cùng một giây trên cả hai node",
				"pg_stat_bgwriter.buffers_checkpoint trên Primary vì số buffer checkpoint cho biết replica đã nhận tới đâu rồi",
				"pg_stat_user_tables.last_autovacuum trên replica vì thời điểm vacuum gần nhất phản ánh độ trễ replay",
			],
			"answer": 0,
			"explain": "pg_stat_replication có các cột lag theo thời gian (PG 10+) và LSN gửi/ghi/flush/replay; so LSN giữa Primary và replica cho độ trễ tính bằng byte. Counter commit/bgwriter/autovacuum không đo vị trí WAL.",
		},
		{
			"id": "pgq24",
			"topic": "Scale, Replication & HA",
			"q": "Báo cáo dài trên hot standby bị huỷ với `canceling statement due to conflict with recovery`. Cách xử lý và đánh đổi?",
			"options": [
				"Tăng max_standby_streaming_delay, hoặc bật hot_standby_feedback (đổi lại bloat ở Primary), hoặc tách replica riêng cho báo cáo",
				"Tắt fsync trên replica để WAL replay nhanh hơn, kịp xong trước khi query bị huỷ và không còn xung đột với bản ghi dọn dòng",
				"Tăng statement_timeout trên Primary để Primary không gửi các bản ghi dọn dead tuples sang replica quá sớm so với query",
				"Chuyển replica sang synchronous commit để query trên replica không bao giờ xung đột với quá trình replay WAL từ Primary",
			],
			"answer": 0,
			"explain": "Xung đột xảy ra khi replay WAL cần xoá dòng mà query trên replica còn cần. Mặc định replay chờ tối đa 30s (max_standby_streaming_delay) rồi huỷ query. Tăng delay làm replica lag; hot_standby_feedback giữ xmin ở Primary nên gây bloat. Tắt fsync không giải quyết xung đột và nguy hiểm cho dữ liệu.",
		},
		{
			"id": "pgq25",
			"topic": "Scale, Replication & HA",
			"q": "Primary cũ bị cô lập mạng rồi quay lại sau khi Patroni đã promote replica. Biện pháp đúng để tránh split brain?",
			"options": [
				"Fencing để node cũ không còn nhận ghi (demote/watchdog/STONITH), leader lease qua etcd/Consul, rồi pg_rewind nối lại làm replica",
				"Cho cả hai node cùng nhận ghi rồi đồng bộ hai chiều bằng streaming replication để không mất dữ liệu của bên nào",
				"Tăng wal_keep_size trên node cũ để các ghi bị lệch được replay lại tự động trên Primary mới sau khi nó quay lại",
				"Trỏ lại PgBouncer về Primary mới là đủ, vì node cũ không còn client nào kết nối tới nữa sau khi failover xong",
			],
			"answer": 0,
			"explain": "Split brain là hai node cùng nhận ghi và lịch sử WAL rẽ nhánh. Cần cơ chế leader lease/fencing để node cũ tự hạ cấp, sau đó pg_rewind (hoặc dựng lại từ base backup) đưa nó về làm replica. Streaming replication chỉ một chiều; client trực tiếp vẫn có thể còn nối vào node cũ.",
		},
	],
	"interviews": [
		{
			"id": "iv_pg1",
			"topic": "Index & Query Plan",
			"q": "Khi một câu query trên Postgres đột nhiên chậm hẳn trên production, quy trình điều tra của bạn là gì?",
			"rubric": [
				("Khoanh vùng: query nào, có bị chờ lock không", ["pg_stat_statements", "pg_stat_activity", "wait_event", "pg_locks", "pg_blocking_pids", "idle in transaction", "log_min_duration_statement"]),
				("Đọc EXPLAIN (ANALYZE, BUFFERS)", ["explain", "buffers", "seq scan", "estimated", "actual", "shared read", "temp written", "rows removed"]),
				("Tìm nguyên nhân: thống kê cũ, bloat, plan đổi", ["analyze", "pg_statistic", "bloat", "autovacuum", "n_dead_tup", "generic plan", "create statistics"]),
				("Sửa an toàn trên production", ["create index concurrently", "concurrently", "partial index", "composite index", "sargable", "set local", "work_mem"]),
			],
			"model_answer": "Trước hết khoanh vùng: dùng pg_stat_statements để thấy query nào tốn total_exec_time và pg_stat_activity/wait_event để xem có bị chờ lock hay transaction idle in transaction không (pg_blocking_pids cho cây blocking). Sau đó chạy EXPLAIN (ANALYZE, BUFFERS) trên đúng tham số thật: so estimated với actual rows, tìm Seq Scan, shared read cao hoặc temp written do tràn work_mem. Nếu ước lượng lệch thì ANALYZE hoặc CREATE STATISTICS; kiểm tra bloat/n_dead_tup và autovacuum; nghi ngờ generic plan với prepared statement. Cách sửa an toàn: CREATE INDEX CONCURRENTLY, composite/partial index, viết lại điều kiện sargable, SET LOCAL work_mem cho job nặng, và đo lại sau khi đổi.",
		},
		{
			"id": "iv_pg2",
			"topic": "MVCC & Vacuum",
			"q": "Giải thích MVCC trong Postgres và tại sao cần Autovacuum?",
			"rubric": [
				("Phiên bản dòng xmin/xmax", ["xmin", "xmax", "ctid", "snapshot", "tuple mới", "append-only", "phiên bản dòng"]),
				("Reader và writer không chặn nhau", ["readers don't block", "reader", "writer", "không chặn", "không bị chặn", "snapshot"]),
				("Dead tuple, bloat và cách VACUUM dọn", ["dead tuple", "bloat", "autovacuum", "visibility map", "hot update", "fillfactor"]),
				("Wraparound và thứ ghim xmin horizon", ["wraparound", "freeze", "autovacuum_freeze_max_age", "idle in transaction", "replication slot", "idle_in_transaction_session_timeout"]),
			],
			"model_answer": "MVCC giữ nhiều phiên bản của cùng 1 dòng: mỗi tuple có xmin (transaction tạo) và xmax (transaction xoá/cũ), UPDATE đánh dấu xmax bản cũ và ghi tuple mới (append-only trong Heap) nên reader dùng snapshot và không chặn writer, writer cũng không chặn reader. Hệ quả là dead tuple tích tụ gây bloat nên cần Autovacuum dọn, cập nhật visibility map cho Index-Only Scan; HOT update và fillfactor giúp giảm bloat. Autovacuum còn freeze tuple cũ để tránh XID wraparound (autovacuum_freeze_max_age). Nhưng transaction idle in transaction hoặc replication slot cũ ghim xmin horizon nên vacuum không dọn được; đặt idle_in_transaction_session_timeout để phòng.",
		},
		{
			"id": "iv_pg3",
			"topic": "Migration, Ops & Outbox/CDC",
			"q": "Bạn cần đổi tên cột hoặc thêm cột NOT NULL trên bảng 100 triệu dòng đang chạy rolling deploy không downtime. Làm từng bước thế nào?",
			"rubric": [
				("Expand & Contract (thêm cột mới, ghi song song)", ["expand", "contract", "dual write", "ghi song song", "cột mới", "backfill", "rolling deploy"]),
				("NOT VALID + VALIDATE CONSTRAINT + lock_timeout", ["not valid", "validate constraint", "lock_timeout", "share update exclusive", "access exclusive", "set not null"]),
				("Index và backfill không chặn ghi", ["create index concurrently", "concurrently", "batch nhỏ", "keyset", "invalid", "sleep"]),
				("Kế hoạch rollback và kiểm soát lock queue", ["rollback", "feature flag", "retry", "lock queue", "pg_stat_activity", "pg_blocking_pids"]),
			],
			"model_answer": "Áp dụng Expand & Contract. Expand: đặt lock_timeout rồi thêm cột mới nullable (chỉ đổi metadata) và tạo index bằng CREATE INDEX CONCURRENTLY. Deploy code ghi song song (dual write) cả cột cũ và cột mới, backfill dữ liệu cũ theo batch nhỏ, dùng keyset và nghỉ giữa các batch. Sau đó thêm CHECK (col IS NOT NULL) NOT VALID rồi VALIDATE CONSTRAINT (chỉ cần share update exclusive, không chặn ghi); từ PG 12 SET NOT NULL tận dụng CHECK đã validate để khỏi quét lại. Contract: chuyển code đọc cột mới ở release sau, bỏ cột cũ cuối cùng. Mỗi bước có thể rollback bằng feature flag, và retry khi lock_timeout để không gây lock queue pile-up.",
		},
		{
			"id": "iv_pg4",
			"topic": "Schema, Constraint & Types",
			"q": "So sánh điểm khác biệt cốt lõi về kiến trúc lưu trữ và MVCC giữa PostgreSQL và MySQL (InnoDB)?",
			"rubric": [
				("Heap Table + ctid vs Clustered Index theo PK", ["heap", "ctid", "clustered index", "primary key", "secondary index"]),
				("Append-only tuple + Vacuum vs Undo Log", ["xmin", "xmax", "vacuum", "undo log", "append-only", "dead tuple"]),
				("Process-per-connection vs Thread-per-connection", ["process", "thread", "pgbouncer", "connection pool", "max_connections"]),
				("Hệ quả thực tế khi thiết kế", ["write amplification", "hot update", "bloat", "uuid", "index-only scan", "covering"]),
			],
			"model_answer": "Lưu trữ: InnoDB dùng Clustered Index nên dữ liệu nằm ngay trong lá của primary key, PK lớn làm phình mọi secondary index; Postgres dùng Heap Table tách riêng và mọi index trỏ qua ctid. MVCC: InnoDB sửa tại chỗ và đẩy bản cũ vào Undo Log, còn Postgres ghi tuple mới (xmin/xmax, append-only) nên cần VACUUM dọn dead tuple. Kết nối: Postgres dùng process-per-connection nên cần PgBouncer/connection pool, MySQL dùng thread-per-connection. Hệ quả: Postgres có write amplification khi UPDATE (giảm nhờ HOT update), bloat cần theo dõi, UUID làm PK ít hại secondary index hơn InnoDB, và Index-Only Scan/covering index phụ thuộc visibility map.",
		},
		{
			"id": "iv_pg5",
			"topic": "Transaction, Isolation & Lock",
			"q": "Hệ thống chuyển tiền thỉnh thoảng báo số dư sai (Lost Update) và log có 'deadlock detected'. Bạn thiết kế lại thế nào?",
			"rubric": [
				("Lost Update ở Read Committed và cách sửa", ["lost update", "read committed", "atomic update", "balance = balance", "for update", "optimistic", "repeatable read"]),
				("Lock ordering chống deadlock", ["lock ordering", "order by id", "circular wait", "wait-for graph", "deadlock_timeout", "thứ tự khoá", "40p01"]),
				("Retry, timeout và mức cô lập", ["retry", "40001", "lock_timeout", "backoff", "serializable", "statement_timeout"]),
				("Lớp bảo vệ cuối ở schema", ["check constraint", "ledger", "double entry", "idempotency key", "unique constraint", "ghi sổ kép"]),
			],
			"model_answer": "Lost Update xảy ra vì ở Read Committed ứng dụng đọc số dư, tính ở app rồi ghi lại; sửa bằng atomic update (balance = balance - x với điều kiện trong WHERE), SELECT ... FOR UPDATE, optimistic locking bằng cột version, hoặc Repeatable Read/Serializable kèm retry. Deadlock phát sinh do hai transfer khoá hai tài khoản theo thứ tự ngược nhau (circular wait): luôn khoá theo thứ tự cố định (lock ordering, ORDER BY id FOR UPDATE) để wait-for graph không có chu trình. Đặt lock_timeout, bắt lỗi 40P01/40001 và retry toàn transaction với backoff. Lớp cuối ở schema: CHECK constraint số dư không âm, bảng ledger ghi sổ kép và idempotency key với unique constraint để retry không chuyển tiền hai lần.",
		},
		{
			"id": "iv_pg6",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"q": "Flash sale 20.000 người cùng mua 500 sản phẩm. Thiết kế phần trừ tồn kho trên Postgres sao cho không oversell và vẫn chịu được hot row?",
			"rubric": [
				("Atomic conditional update + CHECK", ["atomic update", "returning", "oversell", "bán âm", "update có điều kiện", "check constraint"]),
				("Idempotency chống trừ kho hai lần", ["idempotency", "idempotent", "on conflict", "reservation", "order_id", "giữ chỗ"]),
				("Hot row và cách scale", ["hot row", "bucket", "shard", "redis", "decrby", "sub-row", "hàng đợi"]),
				("Giỏ hàng nhiều SKU và deadlock", ["order by", "for update", "lock ordering", "skip locked", "nowait", "deadlock"]),
			],
			"model_answer": "Dùng atomic update: UPDATE inventory SET qty = qty - n WHERE sku = x AND qty >= n RETURNING qty, kết quả 0 dòng nghĩa là hết hàng; thêm CHECK constraint qty >= 0 để chống oversell ở mọi đường ghi. Gắn idempotency key (order_id) vào bảng reservation với ON CONFLICT DO NOTHING trong cùng transaction để retry không trừ kho hai lần. Với giỏ nhiều SKU, khoá theo thứ tự (ORDER BY sku FOR UPDATE) để tránh deadlock rồi rollback nếu thiếu hàng. Nếu một SKU là hot row (hàng chục nghìn ghi/giây vào một dòng), chia nó thành nhiều bucket sub-row hoặc giữ slot bằng Redis DECRBY rồi đồng bộ về DB theo batch, hoặc đưa request vào hàng đợi để xử lý tuần tự có kiểm soát.",
		},
		{
			"id": "iv_pg7",
			"topic": "Search & JSONB",
			"q": "Tìm kiếm sản phẩm trên bảng 5 triệu dòng: user gõ từ khoá tự do, cần tìm chuỗi con, chịu sai chính tả nhẹ, lọc theo danh mục và sắp theo độ liên quan. Bạn xây trên Postgres thế nào và khi nào đổi sang Elasticsearch?",
			"rubric": [
				("Full-text search bằng tsvector", ["tsvector", "websearch_to_tsquery", "generated", "ts_rank", "setweight", "to_tsvector"]),
				("Tìm chuỗi con / sai chính tả bằng trigram", ["pg_trgm", "gin_trgm_ops", "trigram", "similarity", "ilike", "fuzzy"]),
				("Kết hợp lọc danh mục + xếp hạng", ["btree_gin", "composite index", "partial index", "keyset", "recheck", "bitmap"]),
				("Khi nào chuyển sang Elasticsearch", ["elasticsearch", "opensearch", "facet", "analyzer", "synonym", "đa ngôn ngữ", "relevance tuning"]),
			],
			"model_answer": "Dùng cột tsvector GENERATED ALWAYS ... STORED (có setweight cho title/body) với GIN index và websearch_to_tsquery cho input của user, xếp hạng bằng ts_rank. Với tìm chuỗi con và sai chính tả dùng pg_trgm: GIN gin_trgm_ops cho ILIKE '%...%' và similarity/toán tử % cho fuzzy search. Lọc danh mục kết hợp bằng composite hoặc partial index, hoặc btree_gin để gộp cột vô hướng vào GIN; phân trang bằng keyset thay vì OFFSET. Kiểm tra bằng EXPLAIN xem có Bitmap Heap Scan và recheck quá nhiều không. Chuyển sang Elasticsearch/OpenSearch khi cần facet phức tạp, analyzer đa ngôn ngữ, synonym, relevance tuning, hoặc dữ liệu và tải search lớn tới mức làm ảnh hưởng DB OLTP chính.",
		},
		{
			"id": "iv_pg8",
			"topic": "Scale, Replication & HA",
			"q": "Trang chủ chịu 10.000 read/s, bạn thêm Read Replica và gặp lỗi 'vừa tạo xong F5 không thấy'; sếp còn hỏi Primary chết thì sao. Trình bày thiết kế đọc/ghi và HA?",
			"rubric": [
				("Replication lag và read-your-own-writes", ["replication lag", "read-your-own-writes", "session pinning", "pg_current_wal_lsn", "pg_last_wal_replay_lsn", "replay_lag"]),
				("Async vs Sync replication và đánh đổi", ["synchronous_commit", "remote_apply", "synchronous_standby_names", "rpo", "quorum", "latency ghi"]),
				("Failover tự động và chống split brain", ["patroni", "failover", "fencing", "split brain", "pg_rewind", "etcd", "promote"]),
				("Giới hạn của replica và route báo cáo", ["max_standby_streaming_delay", "hot_standby_feedback", "conflict with recovery", "replica riêng", "pgbouncer"]),
			],
			"model_answer": "Streaming replication mặc định là async nên replica có replication lag; request ngay sau khi ghi (read-your-own-writes) phải đọc từ Primary, hoặc session pinning trong vài giây, hoặc chờ replica đạt LSN (so pg_current_wal_lsn với pg_last_wal_replay_lsn, theo dõi replay_lag). Có thể dùng synchronous_commit = remote_apply với synchronous_standby_names để đọc nhất quán và RPO gần 0, nhưng latency ghi tăng theo mạng và mất replica có thể làm treo ghi (nên dùng quorum). HA: dùng Patroni với etcd làm leader lease, tự promote replica; cần fencing để chống split brain và pg_rewind để đưa Primary cũ về làm replica. Báo cáo dài đẩy sang replica riêng, vì max_standby_streaming_delay và hot_standby_feedback là đánh đổi giữa lag và bloat.",
		},
		{
			"id": "iv_pg9",
			"topic": "Migration, Ops & Outbox/CDC",
			"q": "Làm sao đảm bảo mỗi đơn hàng tạo ra đúng một event Kafka dù service crash bất kỳ lúc nào, và vận hành CDC an toàn (lag, replication slot)?",
			"rubric": [
				("Dual-write problem và Outbox", ["dual write", "dual-write", "outbox", "cùng transaction", "atomic", "outbox_events"]),
				("CDC bằng logical replication", ["debezium", "logical replication", "wal_level", "pgoutput", "replication slot", "logical decoding", "publication"]),
				("Consumer idempotent (Inbox)", ["inbox", "idempotent", "at-least-once", "on conflict do nothing", "message_id", "dedup"]),
				("Vận hành slot: lag và WAL đầy đĩa", ["pg_replication_slots", "restart_lsn", "max_slot_wal_keep_size", "wal đầy", "pg_wal", "heartbeat", "replica identity"]),
			],
			"model_answer": "Vấn đề là dual-write: ghi DB rồi gọi Kafka hai bước không nguyên tử, crash giữa chừng sẽ mất hoặc sinh event ma. Giải pháp Transactional Outbox: ghi event vào bảng outbox_events trong cùng transaction với orders (atomic). Debezium đọc WAL bằng logical decoding/pgoutput qua replication slot và publication (cần wal_level = logical) rồi đẩy lên Kafka. Phân phối là at-least-once nên consumer phải idempotent: Inbox table với message_id và ON CONFLICT DO NOTHING trong cùng transaction nghiệp vụ. Vận hành: theo dõi pg_replication_slots (restart_lsn, slot inactive) vì slot không có consumer sẽ làm WAL đầy đĩa trong pg_wal; đặt max_slot_wal_keep_size, heartbeat, và nhớ replica identity cho bảng không có PK.",
		},
		{
			"id": "iv_pg10",
			"topic": "MVCC & Vacuum",
			"q": "Bảng events 300GB phình, autovacuum chạy cả ngày mà n_dead_tup không giảm và có cảnh báo xid age cao. Bạn điều tra và xử lý thế nào?",
			"rubric": [
				("Tìm thứ ghim xmin horizon", ["backend_xmin", "xact_start", "idle in transaction", "pg_replication_slots", "pg_prepared_xacts", "hot_standby_feedback", "xmin horizon"]),
				("Đo bloat và tiến độ vacuum", ["pg_stat_user_tables", "n_dead_tup", "pg_stat_progress_vacuum", "pgstattuple", "last_autovacuum", "vacuum verbose"]),
				("Kiểm tra nguy cơ wraparound", ["datfrozenxid", "relfrozenxid", "freeze", "autovacuum_freeze_max_age", "wraparound", "vacuum freeze"]),
				("Xử lý và phòng ngừa", ["pg_terminate_backend", "idle_in_transaction_session_timeout", "autovacuum_vacuum_scale_factor", "pg_repack", "partition", "fillfactor"]),
			],
			"model_answer": "Dead tuple không giảm dù vacuum chạy nghĩa là có thứ ghim xmin horizon: tìm transaction cũ qua pg_stat_activity (backend_xmin, xact_start, idle in transaction), replication slot trong pg_replication_slots, prepared transaction trong pg_prepared_xacts, hoặc hot_standby_feedback từ replica. Đo bằng pg_stat_user_tables (n_dead_tup, last_autovacuum), pg_stat_progress_vacuum và pgstattuple. Kiểm tra wraparound bằng age(datfrozenxid)/relfrozenxid so với autovacuum_freeze_max_age; vacuum freeze nếu cần. Xử lý: pg_terminate_backend session treo, xoá slot chết, đặt idle_in_transaction_session_timeout; hạ autovacuum_vacuum_scale_factor riêng cho bảng; muốn trả đĩa dùng pg_repack thay vì VACUUM FULL; dài hạn partition theo thời gian và đặt fillfactor để tăng HOT update.",
		},
	],
	"facts": [
		{"kind": "FACT", "title": "COUNT(*) chậm hơn bạn nghĩ", "body": "Do MVCC, Postgres không lưu tổng số dòng toàn cục mà phải đếm những dòng nhìn thấy được trong transaction hiện tại -> COUNT(*) trên bảng lớn tốn Seq/Index-Only Scan.", "tip": "Nếu chỉ cần số gần đúng (vd: dashboard), đọc reltuples từ pg_class cực nhanh (~0ms)!"},
		{"kind": "FACT", "title": "JSONB nhanh hơn JSON thường", "body": "JSON lưu nguyên văn text và phải parse lại mỗi lần query; JSONB lưu dạng nhị phân đã parse và hỗ trợ index GIN cực nhanh.", "tip": "Luôn chọn JSONB trừ khi bắt buộc phải giữ nguyên thứ tự key và khoảng trắng gốc."},
		{"kind": "TIP", "title": "Đặt statement_timeout & lock_timeout", "body": "Một lệnh ALTER TABLE ADD COLUMN bình thường chỉ mất 1ms, nhưng nếu phải xếp hàng chờ 1 SELECT chạy chậm thì nó sẽ giữ AccessExclusiveLock chặn toàn bộ app phía sau!", "tip": "Luôn chạy SET lock_timeout = '3s' trước khi migrate schema trên production."},
		{"kind": "FACT", "title": "TOAST tự nén dữ liệu lớn > 2KB", "body": "Mỗi page Postgres mặc định 8KB. Nếu 1 cột text/jsonb vượt ~2KB, TOAST tự nén và đẩy sang bảng phụ out-of-line nên SELECT không đụng tới cột đó sẽ rất nhanh.", "tip": "Chỉ SELECT đúng cột cần dùng, tránh SELECT * kéo theo dữ liệu TOAST nặng."},
		{"kind": "TIP", "title": "UUIDv4 gây phân mảnh B-Tree Index", "body": "UUIDv4 ngẫu nhiên làm mỗi INSERT nhảy lung tung khắp B-Tree -> cache miss liên tục. UUIDv7 (có timestamp ở đầu) giữ thứ tự chèn tuần tự như BIGINT.", "tip": "Nếu dùng UUID làm PK trên Postgres, hãy ưu tiên UUIDv7 (hàm uuidv7() có sẵn từ Postgres 18)."},
		{"kind": "FACT", "title": "VACUUM FULL khoá toàn bảng", "body": "VACUUM thường chạy nền không khoá app, nhưng chỉ tái sử dụng chỗ trống nội bộ. VACUUM FULL viết lại toàn bộ bảng để trả dung lượng cho OS nhưng giữ AccessExclusiveLock.", "tip": "Trên production muốn thu hồi dung lượng đĩa mà không downtime, hãy dùng pg_repack."},
		{"kind": "TIP", "title": "Trick fillfactor=80 cho bảng UPDATE nhiều", "body": "Nếu bảng hay UPDATE các cột không nằm trong Index, đặt `WITH (fillfactor = 80)` để chừa sẵn 20% trống trong mỗi page 8KB -> Postgres cập nhật ngay trong cùng page (HOT Update) cực nhanh và ít bloat!", "tip": "Kết hợp giảm Index thừa để tối đa hoá tỷ lệ HOT Update (`n_tup_hot_upd` trong `pg_stat_user_tables`)."},
		{"kind": "FACT", "title": "synchronous_commit = off: đổi độ bền lấy độ trễ ghi", "body": "Nếu set `synchronous_commit = off` cho log không quan trọng, commit không chờ fsync WAL nên độ trễ ghi giảm (mức tăng throughput tuỳ tải, không có con số cố định). Nếu crash có thể mất các commit gần nhất, tối đa khoảng 3 lần wal_writer_delay (mặc định 200ms, tức ~0,6s), nhưng KHÔNG làm hỏng DB.", "tip": "Có thể set `SET LOCAL synchronous_commit = off` ngay trong 1 transaction ghi audit/telemetry không quá nhạy cảm."},
		{"kind": "FACT", "title": "TEXT và VARCHAR(n) trong Postgres nhanh y hệt nhau", "body": "Khác với một số DB cũ, Postgres lưu TEXT và VARCHAR bằng cùng 1 cấu trúc varlena bên dưới. Đặt VARCHAR(255) theo thói quen không hề giúp nhanh hơn TEXT!", "tip": "Dùng TEXT kết hợp CHECK (length(col) <= 255) nếu muốn dễ nới giới hạn sau này không cần ALTER TYPE."},
		{"kind": "TIP", "title": "Luôn dùng TIMESTAMPTZ thay cho TIMESTAMP", "body": "`TIMESTAMP` (without time zone) bỏ qua múi giờ rất dễ lệch giờ khi server chuyển UTC/local. `TIMESTAMPTZ` luôn chuẩn hoá lưu UTC nội bộ (vẫn 8 bytes!) và tự đổi theo timezone kết nối.", "tip": "Quy tắc vàng: mọi cột created_at/updated_at trên Postgres luôn là `TIMESTAMPTZ`."},
	],
	"whynots": [
		{
			"id": "wn_include_vs_key",
			"topic": "Index & Query Plan",
			"tag": "B-Tree",
			"q": "Tại sao không nhét thẳng cột SELECT vào Composite Index luôn mà phải tách INCLUDE?",
			"physics": (
				"1) B-Tree phải duy trì sắp xếp theo cột SELECT ở mọi cấp dù không WHERE/ORDER BY -> tăng page split.\n"
				"2) Key nằm ở CẢ Branch nodes (RAM) lẫn Leaf nodes -> giảm fan-out trên page 8KB, đẩy hot pages khỏi shared_buffers.\n"
				"3) UPDATE cột payload khi nằm trong Key gây xáo trộn đường dẫn cây khoá.\n"
				"4) Một key gọn dùng chung cho nhiều query SELECT khác nhau và không chạm giới hạn key length."
			),
			"senior": "Chỉ đưa cột WHERE/JOIN/ORDER BY vào Key; cột chỉ cần ở SELECT đẩy vào INCLUDE (chỉ nằm ở tầng lá để Index-Only Scan).",
			"exception": "Khi thật sự lọc/JOIN/ORDER BY cột đó, hoặc trên MySQL InnoDB (không có INCLUDE) nên vẫn phải ghép cuối Composite Index.",
		},
		{
			"id": "wn_index_all_cols",
			"topic": "Index & Query Plan",
			"tag": "Index",
			"q": "Tại sao không đánh Index cho TẤT CẢ các cột để mọi query đều nhanh?",
			"physics": "Mỗi Index là 1 cây B-Tree riêng phải cập nhật mỗi lần INSERT/UPDATE/DELETE (write amplification), chiếm RAM shared_buffers (đẩy hot data ra khỏi cache), và quan trọng nhất: CHẶN tối ưu HOT Update của Postgres!",
			"senior": "Chỉ đánh index theo workload thực tế, ưu tiên Composite + Partial Index; kiểm tra định kỳ pg_stat_user_indexes để xoá index có idx_scan = 0.",
			"exception": "Bảng Read-only / Data Warehouse (chỉ load batch ban đêm) có thể đánh nhiều index thoải mái.",
		},
		{
			"id": "wn_count_mvcc",
			"topic": "MVCC & Vacuum",
			"tag": "MVCC",
			"q": "Tại sao COUNT(*) trên Postgres không trả về 0ms từ 1 biến đếm tổng?",
			"physics": "Vì MVCC! Tại cùng 1 mili-giây, Transaction A (mở trước) và Transaction B (mở sau) nhìn thấy số dòng sống (xmin/xmax) KHÁC NHAU. Một biến đếm toàn cục duy nhất sẽ phá vỡ tính Isolation.",
			"senior": "Dùng `pg_class.reltuples` cho số ước lượng trên dashboard, hoặc duy trì bảng counter/materialized view riêng nếu cần đếm chính xác tức thì.",
			"exception": "Nếu bảng nhỏ (< 50k rows) hoặc có Index-Only Scan sạch (visibility map all-visible), COUNT(*) vẫn rất nhanh.",
		},
		{
			"id": "wn_uuidv4_pk",
			"topic": "Schema, Constraint & Types",
			"tag": "UUID",
			"q": "Tại sao không dùng UUIDv4 làm Primary Key cho tiện, hoặc SERIAL mãi?",
			"physics": "UUIDv4 ngẫu nhiên hoàn toàn -> mỗi INSERT nhảy vào 1 leaf page ngẫu nhiên của B-Tree, gây page split liên tục và cache miss đĩa cứng. Ngược lại SERIAL/BIGSERIAL lộ tổng số đơn hàng (business leak) và dễ trùng ID khi gộp nhiều shard.",
			"senior": "Dùng UUIDv7 (48-bit timestamp ở đầu + random): vừa duy nhất toàn cục (MSA/sharding), vừa tăng tuần tự nên chèn vào cuối B-Tree như BIGINT.",
			"exception": "Bảng nội bộ nhỏ hoặc không lộ ID ra API ngoài có thể dùng BIGINT GENERATED ALWAYS AS IDENTITY.",
		},
		{
			"id": "wn_dual_write",
			"topic": "Migration, Ops & Outbox/CDC",
			"tag": "Outbox/MQ",
			"q": "Tại sao không INSERT đơn hàng vào Postgres rồi gọi Kafka Producer ngay trong 1 API?",
			"physics": "Bài toán Dual-Write: Postgres COMMIT xong nhưng mạng chập chờn / pod crash ngay trước khi Kafka ACK -> mất event mãi mãi! Ngược lại nếu gọi Kafka trước rồi DB rollback -> phát event ma cho đơn hàng không tồn tại.",
			"senior": "Dùng Transactional Outbox: ghi bảng `outbox_events` trong CÙNG DB transaction với `orders`, rồi dùng Debezium đọc Logical Replication WAL đẩy sang Kafka.",
			"exception": "Dữ liệu telemetry/analytics chấp nhận mất 0.1% có thể bắn fire-and-forget không cần Outbox.",
		},
		{
			"id": "wn_inbox_consumer",
			"topic": "Migration, Ops & Outbox/CDC",
			"tag": "Inbox/MSA",
			"q": "Đã có Outbox ở Producer rồi, tại sao Consumer vẫn cần Inbox Table?",
			"physics": "Debezium/Kafka đảm bảo At-Least-Once (giao ít nhất 1 lần). Khi Consumer xử lý xong logic nhưng crash trước khi commit offset Kafka, lần khởi động lại nó sẽ nhận ĐÚNG message đó lần nữa!",
			"senior": "Consumer lưu `inbox_messages (message_id PRIMARY KEY)` trong CÙNG transaction nghiệp vụ -> INSERT trùng PK tự rollback/skip an toàn 100% (Idempotent Consumer).",
			"exception": "Nếu thao tác nghiệp vụ tự nhiên đã idempotent (vd: `SET status = 'PAID'` với timestamp mới nhất), không cần bảng Inbox riêng.",
		},
		{
			"id": "wn_shared_db_msa",
			"topic": "Scale, Replication & HA",
			"tag": "MSA/DB",
			"q": "Tại sao 5 Microservices không dùng chung 1 Database Postgres cho dễ JOIN?",
			"physics": "Shared DB tạo khớp nối ngầm (tight coupling): 1 service chạy query nặng hoặc giữ lock migration làm sập 4 service kia; không thể scale DB độc lập hay đổi schema mà không phối hợp deploy cả 5 team.",
			"senior": "Áp dụng Database-per-Service. Nếu cần tổng hợp dữ liệu từ nhiều service, dùng Event-Driven CQRS (chiếu view đọc riêng) hoặc API Composition.",
			"exception": "Modular Monolith (1 DB nhưng tách schema/module rạch ròi theo bounded context) hợp lý hơn MSA khi team còn nhỏ.",
		},
		{
			"id": "wn_db_queue_vs_kafka",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"tag": "MQ vs DB",
			"q": "Tại sao không dùng bảng `jobs` trên Postgres (`SKIP LOCKED`) thay hẳn Kafka/RabbitMQ cho mọi thứ?",
			"physics": (
				"1) Write Amplification & Dead Tuples: Mỗi job đổi trạng thái NEW -> RUNNING -> DONE tạo 2-3 tuple mới trên Heap, sinh hàng triệu Dead Tuples ở tải >5.000 msg/s -> Autovacuum & WAL IOPS quá tải.\n"
				"2) Không hỗ trợ Fan-out & Replay: 1 event cần 4 service đọc độc lập với tốc độ khác nhau hoặc tua lại 7 ngày trước — DB queue xoá/xong là mất.\n"
				"3) Polling đốt Connection: Hàng trăm worker SELECT mỗi 50-100ms chiếm connection pool của DB chính."
			),
			"senior": "Dùng `SKIP LOCKED` cho queue nhẹ (<500 job/s) cùng DB; dùng Kafka/RabbitMQ khi cần fan-out nhiều consumer, replay log hoặc throughput lớn.",
			"exception": "Startup/hệ thống vừa dùng `SKIP LOCKED` trên Postgres rất gọn vì bớt hẳn 1 hạ tầng vận hành.",
		},
		{
			"id": "wn_offset_pagination",
			"topic": "Index & Query Plan",
			"tag": "Pagination",
			"q": "Tại sao không dùng `LIMIT 20 OFFSET 1000000` cho phân trang sâu?",
			"physics": (
				"1) Postgres không nhảy thẳng tới vị trí 1.000.000 được vì MVCC cần kiểm tra từng dòng xem có còn sống với snapshot hiện tại không.\n"
				"2) Nó buộc phải quét/đọc đủ 1.000.020 dòng qua Index (hoặc Heap), rồi VỨT BỎ 1.000.000 dòng đầu -> độ phức tạp O(N) càng lật trang sâu càng chậm dần đều và đốt CPU/I/O.\n"
				"3) Nếu có dòng mới chèn vào lúc đang lật trang, kết quả bị trượt lặp dòng (duplicate rows)."
			),
			"senior": "Dùng Keyset (Cursor) Pagination: `WHERE (created_at, id) < ($last_ts, $last_id) ORDER BY created_at DESC, id DESC LIMIT 20` để nhảy thẳng bằng B-Tree trong O(log N).",
			"exception": "Admin dashboard cần nhảy tới đúng 'Trang số 47' và tổng dòng nhỏ (<10.000) vẫn dùng OFFSET được.",
		},
		{
			"id": "wn_ddl_peak_hours",
			"topic": "Migration, Ops & Outbox/CDC",
			"tag": "Migration",
			"q": "Tại sao không chạy thẳng `ALTER TABLE ADD CONSTRAINT ...` hoặc `CREATE INDEX` giờ cao điểm?",
			"physics": (
				"1) `CREATE INDEX` thường giữ `ShareLock` suốt thời gian dựng index (vài phút tới hàng giờ trên bảng lớn) -> chặn MỌI lệnh INSERT/UPDATE/DELETE.\n"
				"2) `ALTER TABLE ADD CHECK/FK` mặc định giữ `AccessExclusiveLock` (hoặc `ShareRowExclusiveLock`) để quét toàn bộ bảng -> cả đọc lẫn ghi đều xếp hàng chờ và timeout dây chuyền.\n"
				"3) Nếu chính lệnh ALTER đó đang phải chờ 1 SELECT chạy chậm phía trước, nó đứng chặn luôn mọi query mới tới phía sau (Lock Queue Pileup)!"
			),
			"senior": "Đặt `SET lock_timeout = '3s'`, dùng `CREATE INDEX CONCURRENTLY`, và với constraint luôn đi 2 bước: `ADD CONSTRAINT ... NOT VALID` -> `VALIDATE CONSTRAINT`.",
			"exception": "Bảng mới tạo chưa có traffic hoặc môi trường dev/bảo trì offline.",
		},
		{
			"id": "wn_vacuum_full",
			"topic": "MVCC & Vacuum",
			"tag": "Vacuum",
			"q": "Tại sao bảng bị phình (bloat) không chạy `VACUUM FULL` cho sạch đĩa luôn?",
			"physics": (
				"1) `VACUUM` thường chạy song song không chặn đọc/ghi, nhưng chỉ đánh dấu chỗ trống bên trong file để Postgres tự tái sử dụng chứ KHÔNG trả dung lượng về OS.\n"
				"2) `VACUUM FULL` tạo hẳn 1 bản sao bảng mới gọn đẹp và đổi tên, nên giữ **`AccessExclusiveLock`** chặn 100% SELECT/INSERT/UPDATE/DELETE suốt thời gian chạy (có thể mất hàng giờ) và cần gấp đôi dung lượng đĩa tạm!"
			),
			"senior": "Giữ Autovacuum chạy đều (`idle_in_transaction_session_timeout` ngắn); khi cần thu hồi đĩa zero-downtime dùng extension `pg_repack`.",
			"exception": "Khi có cửa sổ bảo trì offline hoàn toàn (downtime cho phép) hoặc bảng nhỏ vài chục MB.",
		},
		{
			"id": "wn_enum_timestamp",
			"topic": "Schema, Constraint & Types",
			"tag": "Types",
			"q": "Tại sao không dùng `ENUM` cho cột `status` và `TIMESTAMP` (không TZ) cho `created_at`?",
			"physics": (
				"1) `ENUM` lưu thành type nội bộ trong `pg_enum`: bạn có thể `ALTER TYPE ... ADD VALUE`, nhưng KHÔNG THỂ xoá value hoặc đổi vị trí dễ dàng (và trước PG 12 còn bị cấm chạy ADD VALUE trong transaction!).\n"
				"2) `TIMESTAMP` (without time zone) vứt bỏ thông tin múi giờ -> khi app/DB chạy đa vùng hoặc đổi DST/UTC sẽ bị lệch giờ âm thầm dù cùng tốn 8 bytes như `TIMESTAMPTZ`!"
			),
			"senior": "Dùng `TEXT` + `CHECK` hoặc Lookup Table có FK cho status; luôn dùng `TIMESTAMPTZ` (lưu UTC 8 bytes) cho mọi mốc thời gian.",
			"exception": "Enum cố định vĩnh viễn không bao giờ bỏ bớt giá trị (vd: 4 mùa, giới tính sinh học).",
		},
		{
			"id": "wn_not_in_null",
			"topic": "Index & Query Plan",
			"tag": "NULL Trap",
			"q": "Tại sao không dùng `WHERE id NOT IN (SELECT user_id FROM banned)`?",
			"physics": (
				"1) SQL dùng logic 3 giá trị (TRUE, FALSE, UNKNOWN). `x NOT IN (1, 2, NULL)` tương đương `x != 1 AND x != 2 AND x != NULL`.\n"
				"2) Mọi phép so sánh `x != NULL` đều ra `UNKNOWN` -> cả biểu thức `AND` thành `UNKNOWN` -> `WHERE` loại bỏ sạch sẽ, trả về **0 dòng** dù bảng có 1 triệu user hợp lệ!\n"
				"3) Planner khó tối ưu `NOT IN` thành Hash Anti-Join nếu cột có khả năng nullable."
			),
			"senior": "Luôn dùng `NOT EXISTS (SELECT 1 FROM banned b WHERE b.user_id = u.id)`: an toàn 100% trước NULL và planner chuyển thẳng sang Anti-Join tối ưu.",
			"exception": "Danh sách hằng số tĩnh viết tay chắc chắn không có NULL (vd: `NOT IN ('A', 'B')`).",
		},
		{
			"id": "wn_pgbouncer_prepared",
			"topic": "Scale, Replication & HA",
			"tag": "PgBouncer",
			"q": "Tại sao app kết nối trực tiếp Postgres dễ sập và dùng PgBouncer Transaction Mode lại có bẫy Prepared Statement?",
			"physics": (
				"1) Postgres tạo 1 OS process (~5–10MB RAM) cho mỗi connection -> 2.000 pod mở pool 10 conn = 20.000 process -> hết RAM và nghẽn ProcArray lock.\n"
				"2) Ở chế độ Transaction Pooling, giữa 2 câu SQL khác transaction, client có thể bị gán sang 1 backend Postgres process KHÁC -> nếu driver tạo Session-level Prepared Statement hoặc `SET` biến session mà không dùng `SET LOCAL`, câu sau sẽ báo lỗi không tìm thấy statement hoặc rò rỉ config!"
			),
			"senior": "Dùng PgBouncer Transaction Pooling + dùng `SET LOCAL` trong transaction + bật hỗ trợ protocol-level prepared statements (PgBouncer 1.21+) hoặc tắt prepare ở driver.",
			"exception": "Dịch vụ ít connection (<100 tổng) cần `LISTEN/NOTIFY` dài hạn thì dùng Session Pooling hoặc nối thẳng.",
		},
		{
			"id": "wn_uuidv7",
			"topic": "Schema, Constraint & Types",
			"tag": "UUIDv4 vs v7",
			"q": "Tại sao dùng `UUIDv4` ngẫu nhiên làm Primary Key lại làm B-Tree phình to và chậm dần theo thời gian?",
			"physics": (
				"1) B-Tree sắp xếp theo giá trị khóa. `UUIDv4` ngẫu nhiên hoàn toàn khiến mỗi `INSERT` nhảy vào 1 leaf page bất kỳ trên đĩa thay vì trang cuối.\n"
				"2) Hậu quả: Gây **Page Split** liên tục, hệ số lấp đầy trang giảm còn ~50%, **Cache Hit Ratio** tụt mạnh (không giữ được hot pages trong RAM), và sinh lượng **Full Page Writes** khổng lồ vào WAL!"
			),
			"senior": "Dùng `UUIDv7` (có 48-bit timestamp tăng dần ở đầu -> append-only vào cuối B-Tree như `BIGINT`) hoặc `BIGINT GENERATED ALWAYS AS IDENTITY` nội bộ + UUIDv7 public.",
			"exception": "Bảng nhỏ < 100k dòng hoặc cần che giấu hoàn toàn tốc độ tăng trưởng dữ liệu ở API public (có thể dùng `UUIDv7` chỉ lộ timestamp ms hoặc mã hoá ID).",
		},
		{
			"id": "wn_count_slow",
			"topic": "MVCC & Vacuum",
			"tag": "COUNT(*)",
			"q": "Tại sao `SELECT COUNT(*) FROM orders` trên Postgres lại chậm hơn nhiều người nghĩ?",
			"physics": (
				"1) Do MVCC, mỗi transaction có snapshot `xmin/xmax` riêng; Index không lưu visibility bit cho từng transaction nên Postgres phải kiểm tra **Visibility Map** (và chui xuống Heap nếu trang chưa all-visible).\n"
				"2) Nếu không có `WHERE` thu hẹp, Postgres phải quét toàn bộ Index hoặc toàn bảng `orders` -> tốn I/O và CPU tuyến tính `O(N)`!"
			),
			"senior": "Dùng Keyset Pagination (bỏ tổng số trang), hoặc ước lượng nhanh từ `pg_class.reltuples` (`EXPLAIN` / `pg_stat_user_tables`), hoặc lưu bảng counter cập nhật bất đồng bộ.",
			"exception": "Bảng đã được `VACUUM` sạch (Visibility Map gần 100% all-visible) và có Index nhỏ gọn, hoặc cần đếm chính xác sau filter `WHERE` rất hẹp.",
		},
		{
			"id": "wn_ilike_trgm",
			"topic": "Search & JSONB",
			"tag": "Search/Trigram",
			"q": "Tại sao `WHERE name ILIKE '%coffee%'` vẫn `Seq Scan` dù cột `name` đã có B-Tree Index?",
			"physics": (
				"1) B-Tree sắp xếp chuỗi theo thứ tự từ trái sang phải (prefix). Khi bạn đặt dấu `%` ở đầu (`%coffee%`), Postgres không biết ký tự đầu tiên là gì nên không thể tìm điểm bắt đầu trên cây B-Tree!\n"
				"2) Kết quả: Bắt buộc `Seq Scan` đọc 100% bảng."
			),
			"senior": "Dùng extension `pg_trgm` + `GIN (name gin_trgm_ops)` cho tìm kiếm chứa chuỗi (`%...%`), hoặc dùng `tsvector` + GIN cho Full-Text Search.",
			"exception": "Nếu chỉ tìm tiền tố `LIKE 'coffee%'` (không có `%` ở đầu) và collation là `C` hoặc dùng `text_pattern_ops`, B-Tree vẫn dùng được bình thường.",
		},
		{
			"id": "wn_sargable_date",
			"topic": "Index & Query Plan",
			"tag": "Sargable",
			"q": "Tại sao `WHERE DATE(created_at) = '2026-12-01'` không dùng được Index trên `created_at`?",
			"physics": (
				"1) B-Tree lưu giá trị gốc của `created_at` (`TIMESTAMPTZ`), KHÔNG lưu kết quả sau khi gọi hàm `DATE(...)`.\n"
				"2) Bọc cột trong hàm (`DATE()`, `LOWER()`, `+ 1`) làm điều kiện trở thành **Non-Sargable** -> Postgres phải tính hàm cho từng dòng rồi quét toàn bảng."
			),
			"senior": "Viết lại thành khoảng nửa mở giữ nguyên cột trần: `WHERE created_at >= '2026-12-01 00:00:00+00' AND created_at < '2026-12-02 00:00:00+00'`.",
			"exception": "Nếu bắt buộc lọc theo hàm (như `LOWER(email)`), hãy tạo **Expression Index**: `CREATE INDEX CONCURRENTLY idx_email_low ON users (LOWER(email))`.",
		},
		{
			"id": "wn_or_condition",
			"topic": "Index & Query Plan",
			"tag": "OR Trap",
			"q": "Tại sao `WHERE user_id = 10 OR email = 'a@b.com'` dễ chạy chậm hơn tách thành 2 query?",
			"physics": (
				"1) Một B-Tree đơn trên `user_id` không tìm được `email`, và ngược lại. Nếu 1 trong 2 cột không có index (hoặc selectivity kém), Postgres từ bỏ index và rơi thẳng về `Seq Scan` toàn bảng!\n"
				"2) Kể cả có 2 index, `BitmapOr` vẫn tốn công ghép 2 bitmap lớn."
			),
			"senior": "Đảm bảo cả 2 nhánh đều có Index, hoặc viết lại bằng `UNION` / `UNION ALL` (khi 2 nhánh loại trừ nhau) để mỗi nhánh dùng Index Scan sạch sẽ.",
			"exception": "Hai điều kiện nằm trên CÙNG 1 cột (vd: `status IN ('PAID', 'SHIPPED')`) thì B-Tree xử lý rất tốt.",
		},
		{
			"id": "wn_jsonb_all",
			"topic": "Search & JSONB",
			"tag": "JSONB",
			"q": "Tại sao không lưu toàn bộ bảng nghiệp vụ vào 1 cột `JSONB data` cho khỏi cần migration?",
			"physics": (
				"1) **Mất thống kê cột (`pg_statistic`)**: Postgres không biết phân phối dữ liệu bên trong key của JSONB -> Planner ước lượng sai số dòng (`rows`) -> chọn sai Join (Nested Loop thay vì Hash Join).\n"
				"2) **TOAST & Write Amplification**: Sửa 1 field nhỏ trong JSONB > 2KB buộc Postgres giải nén & ghi lại toàn bộ cục JSONB mới vào WAL + TOAST table!"
			),
			"senior": "Cột lõi (ID, status, foreign key, số tiền, ngày tháng) luôn là cột quan hệ chuẩn; chỉ dùng `JSONB` (kèm GIN Index nếu cần tìm) cho metadata động/thưa.",
			"exception": "Log sự kiện, cấu hình webhook tùy biến của từng tenant, hoặc payload raw từ bên thứ 3.",
		},
		{
			"id": "wn_int_pk",
			"topic": "Schema, Constraint & Types",
			"tag": "INT vs BIGINT",
			"q": "Tại sao mọi bảng chính nên dùng `BIGINT` cho PK thay vì `INT` (`SERIAL`)?",
			"physics": (
				"1) `INT` có giới hạn tối đa ~2,14 tỷ (`2^31 - 1`). Khi bảng có nhiều lượt `INSERT` thất bại/rollback hoặc upsert, sequence vẫn tăng vọt và chạm trần nhanh hơn số dòng thực tế!\n"
				"2) Khi chạm trần (`integer out of range`), toàn bộ hệ thống ngừng ghi; đổi `INT -> BIGINT` trên bảng vài tỷ dòng cần `AccessExclusiveLock` gây downtime rất lớn!"
			),
			"senior": "Luôn dùng `BIGINT GENERATED ALWAYS AS IDENTITY` cho khóa chính ngay từ ngày đầu (chỉ tốn thêm 4 bytes/dòng nhưng tránh thảm họa).",
			"exception": "Bảng danh mục tĩnh siêu nhỏ (< vài nghìn dòng như bảng quốc gia, loại tiền tệ) có thể dùng `SMALLINT` hoặc `INT`.",
		},
		{
			"id": "wn_fk_index",
			"topic": "Schema, Constraint & Types",
			"tag": "FK Index",
			"q": "Tại sao Postgres KHÔNG tự tạo Index cho cột Foreign Key và quên tạo sẽ gây chết lock gì?",
			"physics": (
				"1) Khác MySQL/InnoDB, Postgres chỉ tự tạo Index cho PK/UNIQUE ở bảng cha, **KHÔNG tự tạo Index ở cột FK của bảng con**.\n"
				"2) Khi bạn `DELETE` hoặc `UPDATE PK` ở bảng cha (vd: xóa 1 `user`), Postgres phải kiểm tra xem có dòng con nào ở `orders(user_id)` tham chiếu tới không -> không có Index nên nó **`Seq Scan` toàn bộ bảng `orders`** và giữ lock lâu!"
			),
			"senior": "Luôn tự tạo Index cho mọi cột Foreign Key có khả năng join hoặc bị parent `DELETE/UPDATE` (`CREATE INDEX CONCURRENTLY idx_orders_user_id ON orders(user_id)`).",
			"exception": "Bảng cha chỉ append-only và tuyệt đối không bao giờ `DELETE` hay `UPDATE` khóa chính.",
		},
		{
			"id": "wn_idle_in_tx",
			"topic": "MVCC & Vacuum",
			"tag": "Idle in Tx",
			"q": "Tại sao một connection ở trạng thái `idle in transaction` lại có thể làm phình đĩa TOÀN BỘ database?",
			"physics": (
				"1) Khi 1 transaction mở `BEGIN` rồi quên `COMMIT` (do app gọi HTTP ra ngoài hoặc bug pool), nó giữ nguyên 1 snapshot `xmin` cũ.\n"
				"2) **Autovacuum bị trói tay**: Postgres KHÔNG DÁM dọn bất kỳ dead tuple nào sinh ra sau mốc `xmin` đó trên MỌI bảng vì sợ transaction đang treo kia vẫn cần đọc phiên bản cũ -> Table Bloat bùng nổ toàn DB!"
			),
			"senior": "Không bao giờ gọi HTTP/I/O ngoài trong lúc mở DB transaction; cấu hình `idle_in_transaction_session_timeout = '30s'` và `statement_timeout` trên Postgres.",
			"exception": "Job chạy phân tích đọc dài hạn nên chạy trên Read Replica riêng hoặc cấu hình `hot_standby_feedback` cẩn thận.",
		},
		{
			"id": "wn_select_star",
			"topic": "Index & Query Plan",
			"tag": "SELECT *",
			"q": "Tại sao `SELECT *` trên production lại phá hỏng Index-Only Scan và làm chậm mạng?",
			"physics": (
				"1) Phá **Index-Only Scan**: Nếu bạn đã tạo Covering Index `(user_id) INCLUDE (status)`, nhưng code vẫn `SELECT *`, Postgres buộc phải chạy ngược xuống Heap (và cả TOAST nếu có cột text/jsonb lớn) để lấy các cột còn lại.\n"
				"2) Schema Coupling: Thêm 1 cột `BLOB/TEXT` nặng sau này làm mọi API `SELECT *` tự động chậm và tốn RAM deserialize."
			),
			"senior": "Luôn liệt kê đúng cột cần dùng ở câu `SELECT` (projection ở DTO/EF/SQL) để tối đa Index-Only Scan và giảm băng thông.",
			"exception": "Truy vấn ad-hoc debug bằng tay trên psql/DBeaver.",
		},
		{
			"id": "wn_skip_locked",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"tag": "Queue/SKIP LOCKED",
			"q": "Khi dùng Postgres làm hàng đợi việc nhẹ (Outbox/Job), tại sao `FOR UPDATE` thường lại tắc nghẽn và phải thêm `SKIP LOCKED`?",
			"physics": (
				"1) Nếu 10 worker cùng chạy `SELECT ... LIMIT 1 FOR UPDATE`, Worker 1 khóa dòng #1; 9 worker còn lại **đứng chờ** chính dòng #1 đó thay vì lấy dòng #2..#10 -> cả 10 worker chạy tuần tự như 1 worker!\n"
				"2) `FOR UPDATE SKIP LOCKED` bảo Postgres bỏ qua các dòng đang bị worker khác khóa và bốc ngay dòng rảnh tiếp theo."
			),
			"senior": "Dùng `SELECT id FROM outbox WHERE status='NEW' ORDER BY id LIMIT 50 FOR UPDATE SKIP LOCKED` (và nếu tải >5k–10k msg/s thì chuyển sang Kafka/RabbitMQ + Debezium CDC).",
			"exception": "Khi bắt buộc phải xử lý tuần tự tuyệt đối 1 dòng tại 1 thời điểm theo thứ tự toàn cục.",
		},
		{
			"id": "wn_replica_lag",
			"topic": "Scale, Replication & HA",
			"tag": "Replica Lag",
			"q": "Tại sao tách Read sang Read Replica lại gây lỗi 'vừa tạo đơn xong F5 không thấy đâu'?",
			"physics": (
				"1) Streaming Replication mặc định là **Asynchronous** (WAL gửi từ Primary sang Replica có độ trễ vài chục ms tới vài giây khi tải cao).\n"
				"2) App vừa `INSERT` lên Primary xong, ngay lập tức `SELECT` từ Read Replica -> dữ liệu chưa kịp replay xong trên Replica -> trả về 404 / danh sách rỗng (**Read-your-own-writes anomaly**)."
			),
			"senior": "Đọc ngay sau khi ghi (Checkout, Profile vừa sửa) phải route về **Primary**, hoặc đọc LSN (`pg_current_wal_lsn()`) để chờ Replica đuổi kịp; Read Replica dành cho báo cáo, search, analytics.",
			"exception": "Có thể bật `synchronous_commit = remote_apply` nếu bắt buộc đọc nhất quán tuyệt đối trên Replica, nhưng sẽ đánh đổi bằng latency mọi lệnh ghi.",
		},
		{
			"id": "wn_cte_materialize",
			"topic": "Index & Query Plan",
			"tag": "CTE Materialize",
			"q": "Tại sao `WITH cte AS (...)` đôi khi lại chặn Planner đẩy điều kiện `WHERE` vào bên trong?",
			"physics": (
				"1) Trước Postgres 12, mọi CTE (`WITH`) đều bị ép **Materialize** (chạy hết CTE ra bảng tạm trước rồi mới lọc `WHERE` ở ngoài -> mất Index!).\n"
				"2) Từ PG 12+, CTE không tham chiếu nhiều lần được inline tự động, NHƯNG nếu CTE được gọi >= 2 lần hoặc có từ khóa `MATERIALIZED`, nó vẫn thành **Optimization Fence**."
			),
			"senior": "Hiểu rõ `WITH ... AS MATERIALIZED` (khi muốn ép chạy đúng 1 lần, vd `INSERT/UPDATE ... RETURNING`) vs `NOT MATERIALIZED` (hoặc viết Subquery/JOIN để đẩy predicate xuống Index).",
			"exception": "Khi cố tình cần `MATERIALIZED` để tránh gọi lại 1 hàm tốn CPU hoặc `random()` nhiều lần.",
		},
		{
			"id": "wn_unlogged",
			"topic": "Scale, Replication & HA",
			"tag": "Unlogged Table",
			"q": "Tại sao không đặt bảng quan trọng thành `UNLOGGED` để ghi nhanh gấp 3–5 lần?",
			"physics": (
				"1) `UNLOGGED TABLE` bỏ qua việc ghi **WAL (Write-Ahead Log)** nên tốc độ `INSERT/UPDATE` cực nhanh.\n"
				"2) Đánh đổi chí mạng: Vì không có WAL nên bảng `UNLOGGED` **KHÔNG được nhân bản sang Standby/Replica**, và nếu Postgres crash/restart đột ngột, **toàn bộ dữ liệu trong bảng bị TRUNCATE sạch sẽ về 0 dòng**!"
			),
			"senior": "Tuyệt đối dùng Logged Table (mặc định) cho mọi dữ liệu nghiệp vụ; chỉ dùng `UNLOGGED` cho bảng cache tạm, staging ETL dễ nạp lại, hoặc session có thể mất.",
			"exception": "Dữ liệu tạm tính toán lại được hoàn toàn từ nguồn khác (staging import).",
		},
		{
			"id": "wn_work_mem",
			"topic": "Index & Query Plan",
			"tag": "work_mem Trap",
			"q": "Tại sao thấy query sort chậm lại không nên tăng `work_mem = '512MB'` ở cấp toàn cục (`postgresql.conf`)?",
			"physics": (
				"1) `work_mem` KHÔNG phải giới hạn cho cả server hay cả 1 connection, mà là giới hạn RAM cho **MỖI phép Sort / Hash Join / HashAggregate trong 1 query**!\n"
				"2) Một query phức tạp có 4 phép Hash/Sort × 100 kết nối đồng thời = `4 × 100 × 512MB = 200GB RAM` -> kích hoạt **Linux OOM Killer** bắn sập tiến trình Postgres!"
			),
			"senior": "Giữ `work_mem` mặc định vừa phải (vd: 8MB–32MB) ở cấp global; chỉ dùng `SET LOCAL work_mem = '256MB'` bên trong transaction của job báo cáo/ETL cụ thể.",
			"exception": "Server chuyên dụng ít kết nối đồng thời (OLAP/Data Warehouse) có RAM dư lớn.",
		},
		{
			"id": "wn_delete_partition",
			"topic": "Migration, Ops & Outbox/CDC",
			"tag": "TRUNCATE vs DROP",
			"q": "Tại sao xóa toàn bộ dữ liệu cũ theo tháng không dùng `DELETE FROM logs WHERE ...`, và `TRUNCATE` khác gì `DROP PARTITION`?",
			"physics": (
				"1) `DELETE` hàng chục triệu dòng sinh lượng WAL khổng lồ, đẩy replication lag tăng vọt và để lại hàng chục GB dead tuples gây bloat.\n"
				"2) `TRUNCATE` xóa sạch cả bảng (không theo `WHERE`) và giữ `AccessExclusiveLock`.\n"
				"3) Với Partitioned Table, `DROP TABLE logs_2025_01` (hoặc `DETACH PARTITION CONCURRENTLY` từ PG 14+) giải phóng toàn bộ đĩa cho OS trong vài mili-giây với chi phí gần bằng 0!"
			),
			"senior": "Thiết kế Range Partitioning theo thời gian cho bảng log/event/order lớn để dọn dữ liệu cũ bằng `DETACH PARTITION CONCURRENTLY` + `DROP TABLE`.",
			"exception": "Bảng nhỏ chỉ xóa vài trăm/vài nghìn dòng mỗi ngày thì `DELETE` theo batch (LIMIT 5000) là đủ.",
		},
		{
			"id": "wn_triggers",
			"topic": "Schema, Constraint & Types",
			"tag": "DB Triggers",
			"q": "Tại sao không dùng Database Trigger cho nghiệp vụ gửi thông báo, cộng điểm hay đồng bộ bảng chéo?",
			"physics": (
				"1) **Hidden Side-Effects**: Đọc code backend thấy mỗi lệnh `INSERT order`, không ngờ dưới DB tự chạy 5 trigger ghi sang 5 bảng khác -> cực khó debug, trace log và viết unit test.\n"
				"2) **Sát thủ Bulk Insert**: Trigger chạy `FOR EACH ROW` biến 1 lệnh batch insert 10.000 dòng thành 10.000 lần thực thi hàm tuần tự trong cùng transaction!"
			),
			"senior": "Đưa nghiệp vụ vào tầng Application/Domain + Outbox Pattern; chỉ dùng Trigger cho audit log mức hạ tầng cực gọn hoặc `updated_at`.",
			"exception": "Audit log tuân thủ bảo mật bắt buộc ghi lại mọi sửa đổi kể cả khi DBA sửa tay trực tiếp trên SQL.",
		},
		{
			"id": "wn_plan_cache",
			"topic": "Index & Query Plan",
			"tag": "Plan Cache Trap",
			"q": "Tại sao Prepared Statement chạy 5 lần đầu nhanh, tới lần thứ 6 bỗng nhiên chậm đột biến?",
			"physics": (
				"1) Postgres mặc định dùng **Custom Plan** cho 5 lần gọi đầu tiên (dựa vào giá trị tham số cụ thể như `status = 'FAILED'` chiếm 0.1% -> chọn Index Scan).\n"
				"2) Từ lần thứ 6, nếu chi phí ước lượng tương đương, Postgres chuyển sang **Generic Plan** dùng chung cho mọi tham số -> nếu giá trị phổ biến là `'PAID'` (99%), Generic Plan có thể chọn **`Seq Scan`** và từ đó về sau mọi query `'FAILED'` cũng bị ép chạy Seq Scan!"
			),
			"senior": "Tách riêng câu query hoặc dùng Partial Index (`WHERE status = 'FAILED'`) / `plan_cache_mode = force_custom_plan` cho các cột phân phối dữ liệu lệch (skewed).",
			"exception": "Dữ liệu phân phối đều (như tra cứu theo `user_id` hoặc `order_id` duy nhất).",
		},
		{
			"id": "wn_2pc",
			"topic": "Migration, Ops & Outbox/CDC",
			"tag": "2PC vs Outbox",
			"q": "Tại sao không dùng Distributed Transaction 2PC (`PREPARE TRANSACTION`) để ghi đồng bộ Postgres + Service khác?",
			"physics": (
				"1) **Blocking Protocol**: Khi coordinator sập giữa pha `PREPARE` và `COMMIT`, transaction bị kẹt ở trạng thái `prepared` vô thời hạn.\n"
				"2) Trong suốt lúc kẹt đó, nó **giữ chặt toàn bộ row lock** và **ghim `xmin` chặn Autovacuum**, khiến các bảng liên quan tắc nghẽn dây chuyền!"
			),
			"senior": "Dùng **Transactional Outbox + Saga Pattern** (Eventual Consistency): mỗi service commit local transaction nhanh gọn và giao tiếp qua Message Queue có Idempotency.",
			"exception": "Hệ thống tài chính legacy bắt buộc dùng XA/2PC nội bộ trong cụm kiểm soát chặt và có timeout thu hồi thủ công.",
		},
		{
			"id": "wn_db_queue_10k",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"tag": "DB as Queue",
			"q": "Khi tải lên tới 10.000 msg/giây, tại sao không dùng bảng Postgres làm Message Queue thay cho Kafka/RabbitMQ?",
			"physics": (
				"1) Bảng Queue trên Postgres bị **`INSERT` rồi `UPDATE/DELETE` liên tục** -> sinh dead tuples với tốc độ chóng mặt, Index phình to nhanh hơn bảng, Autovacuum phải chạy hết công suất tranh giành I/O với query nghiệp vụ!\n"
				"2) Polling `SELECT` liên tục đốt CPU và connection pool kể cả khi không có job mới."
			),
			"senior": "Dùng Kafka/RabbitMQ làm broker chuyên dụng; Postgres chỉ giữ vai trò **Outbox/Inbox ngắn hạn** (hoặc dùng Debezium CDC đọc WAL trực tiếp để khỏi phải polling).",
			"exception": "Hệ thống nhỏ/vừa (< 100–500 jobs/giây) dùng `SKIP LOCKED` + Partitioning theo ngày cho bảng job giúp giảm bớt 1 hạ tầng cần vận hành.",
		},
		{
			"id": "wn_char_text",
			"topic": "Schema, Constraint & Types",
			"tag": "CHAR vs TEXT",
			"q": "Tại sao trong Postgres không nên dùng `CHAR(n)` cho mã cố định và `VARCHAR(50)` không nhanh hơn `TEXT`?",
			"physics": (
				"1) `CHAR(n)` tự động **đệm dấu cách (`space-padding`)** cho đủ `n` ký tự -> tốn thêm dung lượng lưu trữ và dễ gây lỗi so sánh chuỗi với app.\n"
				"2) Trong nội bộ Postgres, `VARCHAR(n)` và `TEXT` dùng chung 1 kiểu lưu trữ `varlena` và tốc độ đọc/ghi **giống hệt nhau**; điểm khác duy nhất là `VARCHAR(n)` chặn cứng độ dài ở mức schema."
			),
			"senior": "Dùng `TEXT` kèm `CHECK (length(code) <= 50)` (dễ đổi giới hạn độ dài bằng `NOT VALID` -> `VALIDATE` không cần rewrite/lock bảng như thu hẹp `VARCHAR`).",
			"exception": "Khi cần tuân thủ chuẩn SQL đa DBMS (hoặc ORM yêu cầu rõ `VARCHAR(n)`).",
		},
	],
	"topic_drills": [
		{
			"id": "drill_index_sargable",
			"topic": "Index & Query Plan",
			"title": "Index & Sargable / Composite / Partial",
			"summary": "Tối ưu B-Tree, tránh bọc hàm làm mất Index, chọn thứ tự cột Composite, INCLUDE và Partial Index.",
			"questions": [
				{
					"id": "pgdr_1_1",
					"q": "Truy vấn nào sau đây tận dụng được B-Tree index `idx_orders_created_at (created_at)` (Sargable) mà không ép Postgres chạy Seq Scan?",
					"code": "CREATE INDEX idx_orders_created_at ON orders (created_at);",
					"options": [
						"WHERE created_at >= TIMESTAMPTZ '2026-05-01 00:00+07' AND created_at < TIMESTAMPTZ '2026-06-01 00:00+07'",
						"WHERE DATE(created_at AT TIME ZONE 'Asia/Ho_Chi_Minh') BETWEEN '2026-05-01' AND '2026-05-31'",
						"WHERE EXTRACT(YEAR FROM created_at) = 2026 AND EXTRACT(MONTH FROM created_at) = 5 AND created_at IS NOT NULL",
						"WHERE to_char(created_at, 'YYYY-MM') = '2026-05' ORDER BY created_at DESC LIMIT 1000",
					],
					"answer": 0,
					"explain": "Bọc hàm `DATE()`, `EXTRACT()`, `to_char()` lên cột `created_at` phá vỡ tính Sargable khiến B-Tree không dùng được (trừ khi có expression index khớp y hệt). So sánh khoảng nửa mở `>=` và `<` giữ nguyên cột `created_at` nên dùng Index Range Scan.",
				},
				{
					"id": "pgdr_1_2",
					"q": "Bảng `orders (user_id, status, created_at, total_amount)` thường xuyên chạy truy vấn dưới đây. Composite + Covering Index nào tối ưu nhất?",
					"code": "SELECT id, total_amount FROM orders\nWHERE user_id = $1 AND status = 'PAID'\nORDER BY created_at DESC LIMIT 20;",
					"options": [
						"CREATE INDEX idx_o ON orders (user_id, status, created_at DESC) INCLUDE (id, total_amount);",
						"CREATE INDEX idx_o ON orders (created_at DESC, user_id, status) INCLUDE (id, total_amount);",
						"CREATE INDEX idx_o ON orders (user_id, created_at DESC, status, total_amount, id);",
						"CREATE INDEX idx_o ON orders (status, created_at DESC) INCLUDE (user_id, id, total_amount);",
					],
					"answer": 0,
					"explain": "Quy tắc Equality trước (`user_id`, `status`), Range/Sort sau (`created_at DESC`), còn cột chỉ nằm ở `SELECT` (`id`, `total_amount`) đẩy vào `INCLUDE` để đạt Index-Only Scan mà không phình key ở branch nodes.",
				},
				{
					"id": "pgdr_1_3",
					"q": "Bảng `jobs` có 50 triệu dòng: 99.9% là `'DONE'`, chỉ ~5.000 dòng là `'PENDING'` cần worker quét mỗi giây. Giải pháp Index chuẩn Staff là gì?",
					"options": [
						"Partial Index: CREATE INDEX idx_jobs_pending ON jobs (created_at) WHERE status = 'PENDING';",
						"B-Tree Index thường trên (status, created_at) cho cả 50 triệu dòng, vì status đứng đầu nên lọc 'PENDING' là tức thì",
						"Hash Index trên cột status, kèm CLUSTER bảng theo status để các dòng 'PENDING' nằm cạnh nhau trên đĩa",
						"BRIN Index trên (status, created_at) vì bảng rất lớn và dữ liệu được ghi gần như theo thứ tự thời gian",
					],
					"answer": 0,
					"explain": "Partial Index chỉ lưu ~5.000 dòng `'PENDING'`, kích thước vài trăm KB nằm gọn trong RAM `shared_buffers`, lại KHÔNG bị cập nhật khi job chuyển sang `'DONE'` (giảm write amplification và giúp kích hoạt HOT update khi sửa payload).",
				},
				{
					"id": "pgdr_1_4",
					"q": "Vì sao câu truy vấn `WHERE lower(email) = 'an@example.com'` vẫn chạy Seq Scan dù cột `email` đã có `UNIQUE INDEX`?",
					"options": [
						"B-Tree trên `email` lưu chuỗi nguyên bản (phân biệt hoa/thường), không khớp biểu thức `lower(email)`",
						"UNIQUE INDEX chỉ dùng để chặn trùng khi INSERT, planner không bao giờ dùng nó để tìm kiếm bằng toán tử `=`",
						"Postgres tự động bỏ qua index khi so sánh chuỗi chữ thường, trừ khi bật `enable_indexscan = on` ở cấp session",
						"Thống kê của cột đã cũ, chạy `VACUUM FULL users` sẽ khiến planner chọn Index Scan cho biểu thức `lower(email)`",
					],
					"answer": 0,
					"explain": "Muốn dùng index cho `lower(email)`, phải tạo Expression Index `CREATE UNIQUE INDEX idx_users_email_lower ON users (lower(email));` hoặc dùng kiểu `CITEXT` / case-insensitive ICU collation.",
				},
				{
					"id": "pgdr_1_5",
					"q": "Khi chạy `EXPLAIN (ANALYZE, BUFFERS)`, thấy `Index Only Scan` nhưng `Heap Fetches: 150000` (chậm gần bằng Index Scan). Nguyên nhân gốc là gì?",
					"options": [
						"Visibility Map chưa đánh dấu các page là `all-visible` vì bảng chưa được `VACUUM` kịp sau nhiều lần UPDATE/INSERT",
						"Index bị hỏng cấu trúc (corrupt) nên Postgres buộc phải kiểm tra lại từng dòng ở Heap, cần `REINDEX` để sửa",
						"`shared_buffers` đặt quá lớn nên Postgres ưu tiên đọc Heap từ bộ đệm thay vì đọc từ Index",
						"Câu SELECT thiếu `ORDER BY` trên cột của Index nên planner không được phép bỏ qua bước đọc Heap",
					],
					"answer": 0,
					"explain": "Index-Only Scan chỉ bỏ qua Heap khi Visibility Map xác nhận mọi tuple trong page đều visible với mọi transaction. Nếu page bị dirty do ghi nhiều mà Autovacuum chưa quét kịp, Postgres buộc phải nhảy vào Heap kiểm tra `xmin/xmax` (`Heap Fetches` tăng vọt).",
				},
			],
		},
		{
			"id": "drill_fts_trgm",
			"topic": "Search & JSONB",
			"title": "Full-Text Search (tsvector, GIN, pg_trgm)",
			"summary": "Thiết kế search trong Postgres: Generated tsvector, websearch_to_tsquery, GIN vs GiST và pg_trgm cho ILIKE '%...%'.",
			"questions": [
				{
					"id": "pgdr_2_1",
					"q": "Khi nhận chuỗi tìm kiếm trực tiếp từ ô search của user cuối (có thể gõ ngoặc kép, dấu trừ, ký tự đặc biệt), hàm chuyển đổi tsquery nào an toàn nhất?",
					"options": [
						"websearch_to_tsquery('english', $1), hàm nhận chuỗi tự do của user và không ném lỗi cú pháp",
						"to_tsquery('english', $1) sau khi tầng ứng dụng đã thay mọi dấu cách bằng ' & ' cho đúng cú pháp",
						"to_tsquery('simple', $1) vì cấu hình 'simple' không phân tích cú pháp các toán tử boolean",
						"Ép kiểu trực tiếp $1::tsquery và bọc lệnh trong khối BEGIN ... EXCEPTION để bắt lỗi cú pháp",
					],
					"answer": 0,
					"explain": "`to_tsquery` và `::tsquery` đòi hỏi cú pháp boolean nghiêm ngặt (`&`, `|`, `!`) — user gõ dấu cách hoặc ký tự lạ sẽ ném lỗi syntax 42601. `websearch_to_tsquery` hỗ trợ cú pháp Google (`\"cụm từ\" -loại_trừ OR ...`) và không bao giờ lỗi syntax.",
				},
				{
					"id": "pgdr_2_2",
					"q": "Cách chuẩn nhất từ PostgreSQL 12+ để cột `tsv` luôn đồng bộ với `title` và `body` mà không cần viết Trigger thủ công là gì?",
					"code": "ALTER TABLE docs ADD COLUMN tsv tsvector ...",
					"options": [
						"GENERATED ALWAYS AS (to_tsvector('english', coalesce(title,'') || ' ' || coalesce(body,''))) STORED",
						"DEFAULT to_tsvector('english', title || ' ' || body), vì DEFAULT tự tính lại mỗi lần UPDATE",
						"Dựng Materialized View chứa tsvector rồi REFRESH MATERIALIZED VIEW sau mỗi lần có bài viết mới",
						"Chỉ tạo Expression Index trên to_tsvector('english', title || ' ' || body), NULL sẽ tự được bỏ qua",
					],
					"answer": 0,
					"explain": "Postgres hỗ trợ `GENERATED ALWAYS AS (...) STORED` cho cột `tsvector` (bắt buộc dùng `coalesce` để tránh NULL nuốt toàn bộ chuỗi khi nối `||`), tự động cập nhật khi INSERT/UPDATE và đánh `GIN (tsv)` trực tiếp.",
				},
				{
					"id": "pgdr_2_3",
					"q": "So sánh `GIN` và `GiST` index cho Full-Text Search (`tsvector`) trong Postgres, phát biểu nào ĐÚNG?",
					"options": [
						"GIN tra cứu nhanh hơn và không có false positive nhưng ghi chậm hơn; GiST là lossy index nên phải recheck Heap",
						"GiST luôn tra cứu nhanh hơn GIN trên mọi bảng lớn vì index nhỏ hơn và ít phải đọc trang hơn",
						"GIN chỉ dùng được cho `pg_trgm`, còn `tsvector` bắt buộc dùng GiST vì cần lưu vị trí của từng lexeme",
						"GiST không hỗ trợ xếp hạng `ts_rank` nên phải dùng GIN nếu muốn sắp xếp kết quả theo độ liên quan",
					],
					"answer": 0,
					"explain": "GIN (Generalized Inverted Index) lưu trực tiếp danh sách TID theo từng lexeme nên lookup rất nhanh và không có false positive. GiST băm chữ ký (signature) cố định nên có thể va chạm (lossy), buộc Postgres recheck lại Heap.",
				},
				{
					"id": "pgdr_2_4",
					"q": "Truy vấn `SELECT * FROM products WHERE name ILIKE '%arabica%'` đang Seq Scan. Index nào giải quyết triệt để mà không cần sửa câu SQL?",
					"options": [
						"CREATE EXTENSION pg_trgm; CREATE INDEX idx_p_trgm ON products USING gin (name gin_trgm_ops);",
						"CREATE INDEX idx_p_btree ON products (lower(name) text_pattern_ops) WHERE name IS NOT NULL;",
						"CREATE INDEX idx_p_fts ON products USING gin (to_tsvector('simple', name)) WITH (fastupdate = off);",
						"CREATE INDEX idx_p_hash ON products USING hash (lower(name)) WITH (fillfactor = 75);",
					],
					"answer": 0,
					"explain": "`text_pattern_ops` chỉ hỗ trợ prefix (`LIKE 'arabica%'`), bó tay trước wildcard `%` ở đầu. `tsvector` tìm theo từ (token), không khớp chuỗi con bất kỳ giữa từ. Chỉ `pg_trgm` (`gin_trgm_ops`) băm trigram 3 ký tự mới index được `ILIKE '%arabica%'`.",
				},
				{
					"id": "pgdr_2_5",
					"q": "Khi dùng `pg_trgm`, tại sao câu `WHERE name ILIKE '%a%'` vẫn bị Seq Scan dù đã có `gin_trgm_ops`?",
					"options": [
						"Chuỗi tìm kiếm chỉ có 1 ký tự nên không tạo được trigram (3 ký tự) đủ chọn lọc để tra GIN index",
						"Toán tử `ILIKE` chỉ dùng được index khi mẫu có ít nhất 3 ký tự thường, còn chữ hoa luôn bị ép Seq Scan",
						"`gin_trgm_ops` chỉ hỗ trợ `LIKE` phân biệt hoa thường, nên mọi câu `ILIKE` đều không dùng được index",
						"Planner bỏ qua index vì `enable_seqscan` đang bật, cần tắt tham số này vĩnh viễn trên production",
					],
					"answer": 0,
					"explain": "`pg_trgm` tách chuỗi thành các cụm 3 ký tự (trigram). Với mẫu quá ngắn (1–2 ký tự) hoặc toàn ký tự phổ biến, index không trích xuất được trigram đủ chọn lọc nên Planner chọn Seq Scan.",
				},
			],
		},
		{
			"id": "drill_range_exclude",
			"topic": "Schema, Constraint & Types",
			"title": "Range Types & EXCLUDE USING gist",
			"summary": "Chống trùng lịch bằng tstzrange [), btree_gist, partial EXCLUDE và các CHECK toàn vẹn.",
			"questions": [
				{
					"id": "pgdr_3_1",
					"q": "Tại sao thiết kế bảng `bookings` nên dùng `tstzrange` chuẩn nửa mở `'[)'` thay vì khoảng đóng `'[]'`?",
					"code": "during tstzrange NOT NULL -- mặc định '[)'",
					"options": [
						"Để hai ca liên tiếp `[10:00, 11:00)` và `[11:00, 12:00)` chạm nhau ở 11:00 không bị tính là overlap (`&&` = false)",
						"Vì `tstzrange` không cho phép khai báo khoảng đóng `'[]'`, chỉ chấp nhận dạng nửa mở hoặc mở hoàn toàn",
						"Khoảng nửa mở `'[)'` được Postgres lưu gọn hơn khoảng đóng nên GiST index nhỏ đi gần một nửa",
						"Để EXCLUDE USING gist tự cộng thêm múi giờ của server vào đầu mút phải, tránh lệch giờ khi đổi DST",
					],
					"answer": 0,
					"explain": "Với khoảng đóng `[10:00, 11:00]` và `[11:00, 12:00]`, điểm `11:00` thuộc cả hai khoảng nên `&&` trả về `true` (báo trùng). Khoảng nửa mở `[)` bao gồm đầu mút trái, loại trừ đầu mút phải nên hai ca liên tiếp khớp khít.",
				},
				{
					"id": "pgdr_3_2",
					"q": "Khi tạo `EXCLUDE USING gist (room_id WITH =, during WITH &&)`, Postgres báo lỗi `data type bigint has no default operator class for access method \"gist\"`. Thiếu gì?",
					"options": [
						"Chưa cài `CREATE EXTENSION btree_gist;` để GiST có operator class cho toán tử `=` trên BIGINT",
						"Phải đổi `room_id` sang kiểu `TEXT` vì GiST chỉ hỗ trợ kiểu chuỗi và kiểu khoảng (range)",
						"Phải đổi `USING gist` thành `USING gin` vì GIN mới có operator class cho toán tử `&&` trên range",
						"Cần thêm `PRIMARY KEY (room_id)` trước để Postgres biết cột nào dùng làm khoá của GiST index",
					],
					"answer": 0,
					"explain": "Mặc định GiST không có operator class cho các kiểu vô hướng như `BIGINT`, `INT`, `UUID`, `TEXT` với toán tử `=`. Extension `btree_gist` bổ sung các operator class đó để ghép chung với `tstzrange` trong 1 GiST index.",
				},
				{
					"id": "pgdr_3_3",
					"q": "Chuyện gì xảy ra nếu viết `EXCLUDE USING gist (room_id WITH =, during WITH &&)` mà QUÊN điều kiện `WHERE (status <> 'cancelled')`?",
					"options": [
						"Đơn đã huỷ (`cancelled`) vẫn giữ chặt khung giờ trong GiST index nên không ai đặt lại được giờ đó",
						"Postgres tự động bỏ qua các dòng có `status = 'cancelled'` vì chúng thường chứa `during` rỗng",
						"Constraint không tạo được vì EXCLUDE bắt buộc bảng không có cột nào ngoài `room_id` và `during`",
						"Chỉ làm `SELECT` chậm đi do phải quét thêm các dòng đã huỷ, còn `INSERT` vẫn đặt trùng giờ được",
					],
					"answer": 0,
					"explain": "Partial Exclusion Constraint (`WHERE (status <> 'cancelled')`) giúp loại bỏ các booking đã huỷ khỏi GiST index, cho phép người khác đặt lại khung giờ đó mà vẫn lưu lịch sử đơn huỷ.",
				},
				{
					"id": "pgdr_3_4",
					"q": "CHECK constraint nào bắt buộc nên đi kèm cột `during tstzrange` để tránh dữ liệu rác (`empty` hoặc đầu >= cuối)?",
					"options": [
						"CHECK (NOT isempty(during) AND lower(during) < upper(during))",
						"CHECK (during IS NOT NULL AND length(during) > 0 AND during <> 'infinity')",
						"CHECK (lower(during) <= upper(during) AND during IS NOT NULL)",
						"CHECK (during <@ tstzrange('2020-01-01', 'infinity') AND during IS NOT NULL)",
					],
					"answer": 0,
					"explain": "Trong Postgres, `'empty'::tstzrange` là một giá trị hợp lệ nhưng không có ý nghĩa đặt lịch, và `tstzrange(t1, t1, '[]')` có `lower = upper`. `NOT isempty(during) AND lower(during) < upper(during)` chặn cả hai trường hợp này.",
				},
				{
					"id": "pgdr_3_5",
					"q": "Nếu legacy API bắt buộc bảng có 2 cột `start_at TIMESTAMPTZ, end_at TIMESTAMPTZ` nhưng vẫn muốn chống overlap bằng `EXCLUDE USING gist`, cách nào sạch nhất?",
					"options": [
						"Thêm cột `during tstzrange GENERATED ALWAYS AS (tstzrange(start_at, end_at, '[)')) STORED` rồi đặt EXCLUDE USING gist trên cột đó",
						"Viết trigger `BEFORE INSERT OR UPDATE` dùng `SELECT COUNT(*)` kiểm tra có dòng nào giao khoảng thời gian rồi `RAISE EXCEPTION` nếu trùng lịch",
						"Đặt `UNIQUE (room_id, start_at, end_at)` và thêm CHECK `start_at < end_at` để không còn khoảng nào chồng lên nhau",
						"Khoá ở tầng ứng dụng bằng Redis `SET NX` theo từng `room_id` trước khi INSERT, hết hạn sau vài giây",
					],
					"answer": 0,
					"explain": "Trigger `SELECT COUNT(*)` bị Race Condition ở Read Committed; `UNIQUE (room_id, start_at, end_at)` không chặn được các khoảng giao nhau một phần (`10:00-12:00` vs `11:00-13:00`). Dùng expression hoặc Generated Stored Column `tstzrange` + `EXCLUDE USING gist` an toàn tuyệt đối.",
				},
			],
		},
		{
			"id": "drill_enum_constraints",
			"topic": "Schema, Constraint & Types",
			"title": "Constraints & ENUM vs CHECK vs Lookup",
			"summary": "Chọn giữa ENUM, TEXT + CHECK và Lookup Table + FK; thêm constraint zero-downtime bằng NOT VALID.",
			"questions": [
				{
					"id": "pgdr_4_1",
					"q": "Nhược điểm lớn nhất của `CREATE TYPE status_enum AS ENUM (...)` khi vận hành sản phẩm dài hạn là gì?",
					"options": [
						"Không thể xoá (DROP) hoặc đổi thứ tự 1 giá trị ENUM trực tiếp; muốn bỏ phải tạo type mới và rewrite cột",
						"ENUM tốn 64 bytes cho mỗi dòng vì lưu nguyên chuỗi nhãn, nên bảng lớn bị phình nặng so với TEXT",
						"ENUM không thể đánh B-Tree index và không dùng được trong `ORDER BY`, nên lọc theo status không hiệu quả",
						"Thêm giá trị mới bằng `ALTER TYPE ... ADD VALUE` luôn giữ `ACCESS EXCLUSIVE` và viết lại toàn bộ bảng",
					],
					"answer": 0,
					"explain": "ENUM lưu gọn 4 bytes và đánh index bình thường, nhưng Postgres không hỗ trợ `ALTER TYPE ... DROP VALUE`. Khi business bỏ trạng thái cũ, migration rất cồng kềnh.",
				},
				{
					"id": "pgdr_4_2",
					"q": "Khi nào nên chọn **Lookup Table + FK** (`order_statuses(code, label_vi, sort_order, is_active)`) thay vì `TEXT + CHECK`?",
					"options": [
						"Khi cần metadata (`label_vi`, `sort_order`, `is_active`) cho UI/API, hoặc thêm trạng thái mới bằng `INSERT` mà không cần DDL",
						"Khi muốn bỏ hẳn JOIN khỏi mọi câu truy vấn, vì FK tự nhúng nhãn hiển thị vào từng dòng của `orders`",
						"Khi tập giá trị là hằng số kỹ thuật cố định vĩnh viễn (như `currency`, `channel`), vì Lookup Table nhanh hơn CHECK lúc INSERT",
						"Khi `TEXT + CHECK` không kiểm tra được giá trị lúc INSERT, còn FK thì chặn được cả lệnh `COPY` bulk",
					],
					"answer": 0,
					"explain": "Lookup Table biến việc thêm/ẩn trạng thái (`is_active = false`), đổi nhãn hiển thị (`label_vi`), đổi thứ tự (`sort_order`) thành thao tác dữ liệu thuần tuý (0 DDL migration, 0 lock bảng lớn).",
				},
				{
					"id": "pgdr_4_3",
					"q": "Muốn thêm `CHECK (amount > 0)` lên bảng `payments` 100 triệu dòng ở production mà KHÔNG chặn đọc/ghi, thứ tự lệnh đúng là gì?",
					"options": [
						"1) `ALTER TABLE payments ADD CONSTRAINT chk_amt CHECK (amount > 0) NOT VALID;`  2) `ALTER TABLE payments VALIDATE CONSTRAINT chk_amt;`",
						"1) `ALTER TABLE payments ADD CONSTRAINT chk_amt CHECK (amount > 0);` chạy trực tiếp nhưng đặt `SET LOCAL statement_timeout = '5s'` trước",
						"1) `LOCK TABLE payments IN SHARE MODE;`  2) `ALTER TABLE payments ADD CONSTRAINT chk_amt CHECK (amount > 0);` trong cùng transaction",
						"1) `CREATE INDEX CONCURRENTLY idx_amt ON payments (amount) WHERE amount <= 0;`  2) `ALTER TABLE payments ADD CONSTRAINT chk_amt CHECK (amount > 0);`",
					],
					"answer": 0,
					"explain": "`ADD CONSTRAINT ... CHECK` trực tiếp lấy `ACCESS EXCLUSIVE` lock và quét toàn bảng 100 triệu dòng -> sập API. Tách 2 bước: `NOT VALID` chỉ giữ lock ~2ms để áp dụng cho dòng ghi mới, sau đó `VALIDATE CONSTRAINT` chỉ cần `SHARE UPDATE EXCLUSIVE` lock nên không chặn SELECT/INSERT/UPDATE.",
				},
				{
					"id": "pgdr_4_4",
					"q": "So sánh `TEXT` và `VARCHAR(255)` trong PostgreSQL, nhận định nào chính xác?",
					"options": [
						"Cả hai dùng chung `varlena` nên tốc độ đọc/ghi bằng nhau; `TEXT + CHECK (length(col) <= 255)` dễ nới độ dài hơn về sau",
						"`VARCHAR(255)` luôn nhanh hơn `TEXT` vì Postgres cấp phát cố định 255 bytes cho mỗi giá trị trong RAM",
						"`TEXT` luôn bị đẩy sang bảng TOAST ngoài bảng chính dù chuỗi chỉ dài 10 ký tự nên mỗi lần đọc tốn thêm 1 lần I/O vào bảng TOAST",
						"`VARCHAR(255)` mới được đánh B-Tree index, còn `TEXT` chỉ index được bằng GIN hoặc Hash với giới hạn 2KB",
					],
					"answer": 0,
					"explain": "Trong Postgres, `TEXT` và `VARCHAR(n)` đều dùng `varlena` (chỉ lưu đúng độ dài thực + header, chỉ đẩy sang TOAST khi vượt ngưỡng ~2KB). Dùng `TEXT` + `CHECK` dễ nới/đổi rule bằng `NOT VALID` -> `VALIDATE`.",
				},
				{
					"id": "pgdr_4_5",
					"q": "Một cột `phone TEXT` cho phép `NULL` nhưng nếu khác `NULL` thì không được trùng nhau. Cách ràng buộc nào chuẩn xác?",
					"options": [
						"`UNIQUE (phone)` (hoặc `CREATE UNIQUE INDEX CONCURRENTLY idx_phone ON users (phone) WHERE phone IS NOT NULL;`)",
						"`CHECK (phone IS NULL OR count(phone) = 1)` để mỗi số điện thoại chỉ được xuất hiện đúng một lần",
						"`PRIMARY KEY (phone)` vì khoá chính vẫn cho phép NULL nhưng bắt các giá trị khác NULL phải khác nhau",
						"`UNIQUE (phone) NULLS NOT DISTINCT`, vì tuỳ chọn này cho phép nhiều dòng NULL cùng tồn tại trong cột",
					],
					"answer": 0,
					"explain": "Trong SQL chuẩn và Postgres, `UNIQUE` mặc định coi các giá trị `NULL` là khác nhau (`NULLS DISTINCT`), nên nhiều dòng có `phone IS NULL` vẫn hợp lệ. Dùng Partial Unique Index `WHERE phone IS NOT NULL` còn giúp index nhỏ hơn hẳn nếu đa số user chưa có SĐT.",
				},
			],
		},
		{
			"id": "drill_cte_plans",
			"topic": "Index & Query Plan",
			"title": "CTE, Subquery & Query Plans",
			"summary": "CTE inlining (PG 12+) vs MATERIALIZED, NOT IN null trap, Generic vs Custom Plan & 3 thuật toán Join.",
			"questions": [
				{
					"id": "pgdr_5_1",
					"q": "Từ PostgreSQL 12+, hành vi mặc định của CTE (`WITH x AS (...)`) khi được tham chiếu 1 lần và không có side-effect là gì?",
					"options": [
						"Planner tự động inline CTE vào query chính để đẩy `WHERE`/`LIMIT` xuống và dùng Index, trừ khi có `AS MATERIALIZED`",
						"CTE luôn được tạo thành bảng tạm trên đĩa và chạy đúng 1 lần, bất kể nó được tham chiếu mấy lần",
						"CTE luôn thực thi song song bằng các background worker, bất kể kích thước dữ liệu hay có side-effect không",
						"CTE chỉ chạy được trong `SELECT`; câu lệnh `UPDATE`/`DELETE ... RETURNING` phải viết bằng subquery thường",
					],
					"answer": 0,
					"explain": "Trước PG 12, CTE là optimization fence (luôn materialize). Từ PG 12+, CTE không có side-effect và được gọi 1 lần sẽ được inline mặc định; ta dùng `AS MATERIALIZED` khi cố tình muốn tính 1 lần hoặc chặn pushdown.",
				},
				{
					"id": "pgdr_5_2",
					"q": "Tại sao `SELECT * FROM users WHERE id NOT IN (SELECT user_id FROM banned_users)` trả về **0 dòng** dù bảng `users` có 1 triệu người?",
					"options": [
						"Bảng `banned_users` có ít nhất 1 dòng `user_id IS NULL`; `id NOT IN (1, NULL)` luôn cho kết quả `UNKNOWN`",
						"`NOT IN` chỉ so sánh đúng khi hai bên cùng kiểu `TEXT`; với `BIGINT` Postgres ngầm ép kiểu rồi trả về tập rỗng",
						"Postgres giới hạn danh sách `NOT IN` tối đa 1.000 phần tử, vượt quá thì kết quả bị cắt thành tập rỗng",
						"Subquery thiếu `ORDER BY` và `DISTINCT` nên planner coi như tập kết quả không xác định và loại hết dòng",
					],
					"answer": 0,
					"explain": "`x NOT IN (a, NULL)` tương đương `x <> a AND x <> NULL`, mà `x <> NULL` là `UNKNOWN` -> toàn bộ biểu thức `WHERE` thành `UNKNOWN` nên không dòng nào lọt qua. Luôn thay bằng `NOT EXISTS (...)` hoặc lọc `WHERE user_id IS NOT NULL`.",
				},
				{
					"id": "pgdr_5_3",
					"q": "Prepared Statement chạy 5 lần đầu 2ms (`Index Scan`), tới lần thứ 6 bỗng chậm 800ms (`Seq Scan`). Chuyện gì đã xảy ra?",
					"options": [
						"Từ lần 6 Postgres có thể chuyển sang Generic Plan; với cột dữ liệu lệch (skewed) nó chọn Seq Scan",
						"Sau 5 lần gọi, Postgres tự xoá Index khỏi `shared_buffers` để nhường chỗ cho plan cache của Prepared Statement",
						"Autovacuum kích hoạt `ANALYZE` đúng vào lần gọi thứ 6 và làm thống kê của cột bị reset về giá trị mặc định",
						"Driver tự chuyển connection sang Read Replica từ lần thứ 6 nên bị cache lạnh và phải quét toàn bảng",
					],
					"answer": 0,
					"explain": "5 lần đầu dùng Custom Plan theo giá trị tham số cụ thể; từ lần 6 nếu chi phí ước lượng tương đương, Postgres chuyển sang Generic Plan. Với cột lệch nặng (99% `'PAID'`, 0.1% `'FAILED'`), dùng Partial Index hoặc `plan_cache_mode = force_custom_plan`.",
				},
				{
					"id": "pgdr_5_4",
					"q": "Trong `EXPLAIN (ANALYZE, BUFFERS)`, thuật toán Join nào phù hợp nhất khi nối 1 bảng nhỏ (100 dòng sau lọc) với 1 bảng lớn (50 triệu dòng có Index trên cột join)?",
					"options": [
						"Nested Loop Join: duyệt 100 dòng outer, mỗi dòng tra 1 lần Index Scan trên bảng inner",
						"Hash Join: build hash table từ bảng 100 dòng rồi quét tuần tự toàn bộ 50 triệu dòng để dò khớp",
						"Merge Join: sort cả hai bảng theo cột join rồi trộn, vì thuật toán này luôn nhanh nhất với bảng lớn",
						"Hash Join sau khi Bitmap Heap Scan toàn bộ bảng 50 triệu dòng, vì Bitmap luôn nhanh hơn Index Scan",
					],
					"answer": 0,
					"explain": "Nested Loop cực nhanh khi tập outer nhỏ và inner có Index (chỉ 100 lần tra B-Tree O(log N)). Hash Join hợp khi nối 2 tập vừa/lớn không có index; Merge Join hợp khi cả 2 đầu đã được sort sẵn (ví dụ qua Index).",
				},
				{
					"id": "pgdr_5_5",
					"q": "Trong `WITH RECURSIVE` duyệt cây danh mục, làm sao chống vòng lặp vô tận nếu dữ liệu bị lỗi A -> B -> A?",
					"options": [
						"Thêm điều kiện dừng `WHERE depth < 20` hoặc dùng mệnh đề `CYCLE id SET is_cycle USING path` (PG 14+)",
						"Đặt `SET statement_timeout = '1s'` cho session, Postgres sẽ tự cắt vòng lặp và trả về kết quả đã duyệt được",
						"Dùng `UNION` thay cho `UNION ALL` là đủ trong mọi trường hợp vì `UNION` tự loại các hàng trùng nhau",
						"Postgres tự phát hiện vòng lặp A -> B -> A và dừng sau 3 bước lặp mà không cần khai báo gì thêm",
					],
					"answer": 0,
					"explain": "Cẩn thận: nếu `depth` tăng mãi hoặc đường đi tạo chu trình, thêm `depth < 20` hoặc `CYCLE` (PG 14+) để cắt nhánh đệ quy ngay trong recursive term.",
				},
			],
		},
		{
			"id": "drill_isolation_mvcc",
			"topic": "Transaction, Isolation & Lock",
			"title": "Isolation Levels & MVCC Anomalies",
			"summary": "Read Committed vs Repeatable Read vs Serializable, Lost Update, Write Skew & Vacuum xmin pinning.",
			"questions": [
				{
					"id": "pgdr_6_1",
					"q": "Ở mức mặc định **Read Committed**, 2 transaction chạy song song: đọc `balance = 100`, mỗi bên tự cộng thêm 50 ở app rồi `UPDATE SET balance = 150`. Kết quả là 150 thay vì 200. Đây là lỗi gì?",
					"options": [
						"Lost Update: cả hai transaction đọc cùng giá trị cũ 100 rồi ghi đè lên kết quả của nhau",
						"Dirty Read: tx này đọc được số dư chưa commit của tx kia rồi cộng thêm 50 trên con số đó",
						"Write Skew: mỗi tx ghi vào một dòng khác nhau nên không tx nào phát hiện xung đột với tx còn lại",
						"Phantom Read: câu SELECT lần hai trong cùng tx thấy thêm một dòng mới do tx khác vừa commit chèn vào",
					],
					"answer": 0,
					"explain": "Read Committed không cho phép Dirty Read, nhưng mỗi câu lệnh lấy snapshot mới nên 2 tx đọc cùng `100` và ghi đè lên nhau -> Lost Update. Giải pháp: `SET balance = balance + 50` hoặc `SELECT ... FOR UPDATE` hoặc `Repeatable Read`.",
				},
				{
					"id": "pgdr_6_2",
					"q": "Nếu đổi sang **Repeatable Read**, khi Tx1 và Tx2 cùng sửa **CÙNG 1 DÒNG** (Tx1 commit trước), điều gì xảy ra với Tx2?",
					"options": [
						"Tx2 bị abort với `ERROR: could not serialize access due to concurrent update` (SQLSTATE 40001) và app phải retry",
						"Tx2 chờ Tx1 commit rồi âm thầm ghi đè lên dòng với giá trị tính từ snapshot cũ, giống hệt Read Committed",
						"Tx2 tự động chạy lại câu UPDATE trên phiên bản mới của dòng sau khi Tx1 commit, không cần app xử lý",
						"Postgres trả về `UPDATE 0` mà không báo lỗi vì dòng đã bị Tx1 thay đổi sau thời điểm snapshot",
					],
					"answer": 0,
					"explain": "Ở Repeatable Read, Postgres dùng First-Committer-Wins cho row update: thấy dòng đã bị tx khác sửa sau thời điểm snapshot của Tx2 thì lập tức abort Tx2 với mã `40001` (`serialization_failure`).",
				},
				{
					"id": "pgdr_6_3",
					"q": "Quy định bệnh viện: luôn phải có ít nhất 1 bác sĩ trực. Hiện có A và B cùng trực. Tx1 rút A nghỉ (sau khi check thấy còn B); đồng thời Tx2 rút B nghỉ (sau khi check thấy còn A). Mức **Repeatable Read** có chặn được lỗi này không?",
					"options": [
						"Không. Đây là Write Skew trên 2 dòng khác nhau; chỉ Serializable (SSI) hoặc khoá một dòng chung (`FOR UPDATE`) mới chặn được",
						"Có, vì Repeatable Read của Postgres thực chất đã là Serializable nên mọi bất thường đọc/ghi, kể cả Write Skew, đều bị phát hiện",
						"Có, vì `COUNT(*)` trong Tx1 và Tx2 tự lấy khoá bảng chia sẻ nên bên commit sau sẽ bị abort với lỗi 40001",
						"Không, nhưng chỉ cần hạ xuống Read Committed và thêm CHECK trên bảng là đủ để chặn Write Skew trên 2 dòng",
					],
					"answer": 0,
					"explain": "Repeatable Read chỉ phát hiện xung đột khi 2 tx ghi vào CÙNG 1 dòng. Ở Write Skew, Tx1 sửa dòng A còn Tx2 sửa dòng B nên cả hai đều commit trót lọt -> mất sạch bác sĩ trực! Dùng `ISOLATION LEVEL SERIALIZABLE` (SSI) sẽ phát hiện rw-antidependency và abort 1 bên.",
				},
				{
					"id": "pgdr_6_4",
					"q": "Tại sao một transaction `BEGIN; SELECT ...` để quên không `COMMIT` (trạng thái `idle in transaction`) suốt 3 tiếng có thể làm cả hệ thống chậm dần?",
					"options": [
						"Nó ghim mốc `xmin` nên Autovacuum không dọn được dead tuples mới sinh ra trên mọi bảng, bloat tăng dần",
						"Nó chiếm trọn một slot trong WAL buffer nên mọi transaction khác phải chờ `fsync` lâu hơn sau mỗi COMMIT",
						"Nó khoá toàn bộ thao tác `SELECT` của các user khác trên những bảng nó đã đọc cho tới khi bị kill",
						"Nó tự động nâng isolation level của cả cluster lên Serializable nên tỉ lệ abort do 40001 tăng dần",
					],
					"answer": 0,
					"explain": "MVCC phải giữ lại mọi phiên bản dòng cũ phát sinh sau `xmin` của transaction đang mở. Vì vậy `idle_in_transaction_session_timeout` là cấu hình bắt buộc trên production.",
				},
				{
					"id": "pgdr_6_5",
					"q": "Trong PostgreSQL, mức `READ UNCOMMITTED` hoạt động thực tế như thế nào?",
					"options": [
						"Hoạt động y hệt `READ COMMITTED`: Postgres chấp nhận cú pháp nhưng không bao giờ cho phép Dirty Read",
						"Cho phép đọc dữ liệu chưa commit của transaction khác đang chạy dở, đổi lại SELECT không cần snapshot",
						"Ép mỗi SELECT lấy `ACCESS SHARE` lock lên cả bảng để đảm bảo luôn đọc dữ liệu mới nhất đã ghi",
						"Bị từ chối với lỗi cú pháp vì Postgres chỉ hỗ trợ ba mức: Read Committed, Repeatable Read, Serializable",
					],
					"answer": 0,
					"explain": "Postgres chấp nhận cú pháp `READ UNCOMMITTED` theo chuẩn SQL nhưng ánh xạ nội bộ thành `READ COMMITTED` nhờ kiến trúc MVCC.",
				},
			],
		},
		{
			"id": "drill_locks_deadlock",
			"topic": "Transaction, Isolation & Lock",
			"title": "Locks, FOR UPDATE, SKIP LOCKED & Deadlock (Lock Ordering)",
			"summary": "Phá vỡ Circular Wait bằng Lock Ordering, bẫy ANY($1), lock_timeout, NOWAIT vs SKIP LOCKED.",
			"questions": [
				{
					"id": "pgdr_7_1",
					"q": "Vì sao câu `UPDATE inventory SET qty = qty - 1 WHERE id = ANY($1)` vẫn có thể gây Deadlock khi 2 request truyền cùng tập ID nhưng khác thứ tự (hoặc plan chọn Hash/Seq Scan)?",
					"options": [
						"Thứ tự khoá dòng của `UPDATE ... ANY($1)` do plan quyết định; phải khoá trước bằng CTE `SELECT ... ORDER BY id FOR UPDATE`",
						"`ANY($1)` tự động nâng cấp lên `ACCESS EXCLUSIVE` lock toàn bảng nên hai request luôn chờ nhau vòng tròn",
						"`UPDATE` không lấy row lock ở Read Committed mà chỉ khoá tại thời điểm COMMIT, nên các tx va chạm nhau",
						"Chỉ cần sort mảng `$1` ở app là Postgres chắc chắn khoá đúng thứ tự đó, nên Deadlock ở đây chỉ có thể do lỗi của driver hoặc ORM",
					],
					"answer": 0,
					"explain": "Ngay cả khi mảng `$1` đã sort ở app, Planner có thể chọn Bitmap Heap Scan (theo thứ tự trang vật lý trên đĩa) hoặc Hash Join làm thứ tự chạm dòng khác nhau giữa các tx. Khoá tường minh trong CTE có `ORDER BY id FOR UPDATE` mới ép thứ tự acquire lock đồng nhất.",
				},
				{
					"id": "pgdr_7_2",
					"q": "Về mặt lý thuyết đồng thời, tại sao quy ước mọi transaction khoá dòng theo `ORDER BY id ASC` lại **triệt tiêu hoàn toàn Deadlock** giữa các lệnh đó?",
					"options": [
						"Nó phá vỡ điều kiện Circular Wait: đồ thị chờ (Wait-For Graph) trở thành đồ thị có hướng không chu trình (DAG)",
						"Nó khiến Postgres chuyển sang chạy tuần tự từng transaction một nên không còn hai tx nào chờ nhau",
						"Nó làm Postgres bỏ qua row lock đối với các dòng đã được sắp xếp, nhờ vậy không ai phải chờ ai",
						"Nó rút `deadlock_timeout` xuống 0ms nên Deadlock Detector phát hiện và huỷ tx ngay trước khi vòng chờ hình thành",
					],
					"answer": 0,
					"explain": "Nếu một transaction chỉ có thể giữ lock `id = i` rồi xin thêm `id = j` với `j > i`, thì không bao giờ tồn tại chu trình `T1 -> T2 -> ... -> T1` trong Wait-For Graph.",
				},
				{
					"id": "pgdr_7_3",
					"q": "So sánh `FOR UPDATE NOWAIT` và `FOR UPDATE SKIP LOCKED`, cặp trường hợp sử dụng nào chuẩn nhất?",
					"options": [
						"`NOWAIT`: API cần fail-fast, báo lỗi 55P03 ngay khi dòng đang bận; `SKIP LOCKED`: worker queue bỏ qua dòng đang bị giữ",
						"`NOWAIT`: dùng cho job queue để worker bỏ qua dòng bận; `SKIP LOCKED`: dùng cho API thanh toán để chờ tới lượt",
						"Cả hai đều chờ tối đa `lock_timeout` rồi mới trả lỗi, khác nhau ở chỗ `SKIP LOCKED` trả thêm các dòng đã commit",
						"`SKIP LOCKED` an toàn cho job queue vì nó không bao giờ gây Deadlock, còn `NOWAIT` thì chắc chắn gây Deadlock",
					],
					"answer": 0,
					"explain": "`NOWAIT` ném lỗi `55P03 (lock_not_available)` tức thì nếu dòng mục tiêu đang bị khoá. `SKIP LOCKED` lặng lẽ nhảy qua các dòng đang bị khoá để lấy dòng rảnh tiếp theo, giúp worker queue không bao giờ block nhau.",
				},
				{
					"id": "pgdr_7_4",
					"q": "Tại sao trong production nên đặt `SET LOCAL lock_timeout = '2s'` cho các migration DDL (`ALTER TABLE`) hoặc transaction nhạy cảm?",
					"options": [
						"`ALTER TABLE` xin `ACCESS EXCLUSIVE` mà phải chờ query dài thì mọi truy vấn đến sau xếp hàng sau nó; `lock_timeout` huỷ nó sớm",
						"Để Postgres tự động kill mọi query đang chạy quá 2 giây trên bảng đó, giải phóng lock cho ALTER TABLE",
						"Để Deadlock Detector chạy sau 2 giây thay vì 1 giây, giảm số lần quét đồ thị chờ khi chạy migration",
						"Để tắt hoàn toàn row-level lock trên bảng trong lúc migration, tránh tranh chấp với các transaction ghi đang chạy song song cùng lúc",
					],
					"answer": 0,
					"explain": "Hàng đợi lock trong Postgres là FIFO: 1 lệnh `ALTER TABLE` đứng chờ sẽ chặn sạch mọi `SELECT` mới phía sau! Đặt `lock_timeout` (kèm retry vòng lặp) giúp fail-fast an toàn thay vì gây Lock Queue Pile-up.",
				},
				{
					"id": "pgdr_7_5",
					"q": "Tham số `deadlock_timeout` (mặc định `1s`) có ý nghĩa chính xác là gì?",
					"options": [
						"Thời gian một transaction chờ lock trước khi Postgres chạy bộ phát hiện Deadlock quét đồ thị chờ",
						"Thời gian tối đa một transaction được phép chạy kể từ `BEGIN` trước khi Postgres tự động kill nó",
						"Thời gian Postgres tiếp tục giữ row lock của một transaction đã `COMMIT` để đảm bảo Durability",
						"Khoảng nghỉ trước khi ứng dụng tự retry transaction vừa bị chọn làm nạn nhân của Deadlock",
					],
					"answer": 0,
					"explain": "Kiểm tra đồ thị chờ rất tốn CPU nếu chạy mỗi lần chờ lock. Vì đa số lock được nhả trong vài mili-giây, Postgres chỉ chạy Deadlock Detector sau khi 1 session chờ quá `deadlock_timeout` (mặc định 1s).",
				},
			],
		},
		{
			"id": "drill_oversell_atomic",
			"topic": "Concurrency Patterns (Oversell/Queue)",
			"title": "Oversell & Atomic Update",
			"summary": "Chống bán quá tồn kho (Flash Sale), bẫy Read-Then-Write, Idempotency Key & kiểm tra số dư ví.",
			"questions": [
				{
					"id": "pgdr_8_1",
					"q": "Trong Flash Sale 5.000 req/s, câu SQL nào chống bán âm tồn kho (`oversell`) vừa nhanh vừa an toàn ở mức cô lập mặc định Read Committed?",
					"options": [
						"UPDATE inventory SET qty = qty - $2 WHERE sku_id = $1 AND qty >= $2 RETURNING qty; -- 0 dòng = hết hàng",
						"SELECT qty FROM inventory WHERE sku_id = $1; rồi nếu đủ ở app thì chạy UPDATE qty = qty - $2",
						"LOCK TABLE inventory IN EXCLUSIVE MODE; rồi SELECT kiểm tra và UPDATE trong cùng transaction",
						"UPDATE inventory SET qty = qty - $2 WHERE sku_id = $1; rồi kiểm tra ở app, nếu qty < 0 thì ROLLBACK",
					],
					"answer": 0,
					"explain": "Atomic conditional `UPDATE ... WHERE qty >= $2 RETURNING qty` gộp bước kiểm tra và trừ vào 1 lệnh duy nhất: Postgres tự lấy row lock, đánh giá lại `WHERE qty >= $2` trên phiên bản mới nhất sau khi tx trước commit, và trả về 0 dòng nếu hết hàng.",
				},
				{
					"id": "pgdr_8_2",
					"q": "Giả sử bảng `inventory` đã dùng Atomic `UPDATE`, nên gắn thêm ràng buộc nào ở tầng schema như lớp phòng thủ cuối cùng (Defense-in-Depth)?",
					"options": [
						"`ALTER TABLE inventory ADD CONSTRAINT chk_qty_non_neg CHECK (qty >= 0);` để DB tự chặn mọi lệnh làm kho âm",
						"Tạo `UNIQUE INDEX` trên `(sku_id, qty)` để mỗi mức tồn kho của một SKU chỉ xuất hiện một lần",
						"Đổi kiểu cột `qty` sang `SMALLINT` để Postgres tự báo lỗi `out of range` khi số lượng xuống thấp",
						"Không cần thêm ràng buộc nào vì `UPDATE ... WHERE qty >= $2` đã đủ để không bao giờ xuất hiện giá trị âm",
					],
					"answer": 0,
					"explain": "`CHECK (qty >= 0)` đảm bảo dù bất kỳ đoạn code hay script sửa tay nào chạy nhầm `UPDATE inventory SET qty = qty - 1` thiếu `WHERE`, DB vẫn chặn đứng không bao giờ để tồn kho âm.",
				},
				{
					"id": "pgdr_8_3",
					"q": "Khi trừ tồn kho thành công nhưng API bị timeout mạng khiến client gửi lại đúng request thanh toán đó lần 2, làm sao tránh trừ kho 2 lần?",
					"options": [
						"Gửi `idempotency_key`, `INSERT ... ON CONFLICT DO NOTHING` vào bảng reservation ngay trong CÙNG transaction với `UPDATE inventory`",
						"Dùng `SELECT ... FOR UPDATE SKIP LOCKED` trên bảng `inventory` để request thứ hai bị bỏ qua khi request đầu đang giữ khoá trên dòng tồn kho",
						"Tăng `lock_timeout` lên 30 giây để request retry luôn chờ được request gốc hoàn tất rồi mới chạy tiếp",
						"Chuyển transaction sang `Repeatable Read` vì snapshot cố định tự nhận ra request gửi lại giống hệt request cũ",
					],
					"answer": 0,
					"explain": "Isolation level chỉ bảo vệ các tx chạy đồng thời, không chặn 2 request giống hệt nhau đến nối tiếp. Lưu `order_id` / `idempotency_key` với `UNIQUE` constraint trong cùng DB transaction đảm bảo dù retry 10 lần cũng chỉ trừ kho đúng 1 lần.",
				},
				{
					"id": "pgdr_8_4",
					"q": "1 đơn hàng cần trừ tồn kho của 3 SKU khác nhau `[sku_3, sku_1, sku_2]`. Viết thế nào để vừa không oversell vừa không Deadlock?",
					"options": [
						"Trong 1 tx: khoá bằng CTE `SELECT ... WHERE sku_id = ANY($1) ORDER BY sku_id FOR UPDATE`, rồi UPDATE có `qty >= req.qty`; thiếu 1 SKU thì ROLLBACK",
						"Chạy 3 câu `UPDATE ... WHERE qty >= $n` riêng lẻ theo đúng thứ tự mảng client gửi lên, nếu lỗi giữa chừng thì ROLLBACK cả đơn hàng đó",
						"Dùng `FOR UPDATE SKIP LOCKED` để bỏ qua SKU đang bị đơn khác giữ rồi trừ phần còn lại của giỏ hàng trong cùng transaction",
						"Đặt `synchronous_commit = off` cho transaction trừ kho để COMMIT nhanh hơn và rút ngắn thời gian giữ lock của từng SKU",
					],
					"answer": 0,
					"explain": "Khoá tất cả SKU liên quan theo thứ tự `ORDER BY sku_id` trước để triệt tiêu Deadlock, kiểm tra đủ số lượng cho toàn bộ giỏ hàng; nếu bất kỳ SKU nào thiếu hàng (`updated_count < expected_count`), `ROLLBACK` toàn bộ đơn.",
				},
				{
					"id": "pgdr_8_5",
					"q": "Với 1 SKU siêu hot (10.000 req/s dồn vào 1 dòng duy nhất trên `inventory`), hàng đợi row lock trên Postgres bị nghẽn cổ chai. Kiến trúc Senior/Staff để scale bước tiếp theo là gì?",
					"options": [
						"Chia tồn kho của SKU nóng thành nhiều bucket row (vd 16 sub-rows) hoặc giữ slot bằng Redis `DECRBY` rồi đồng bộ về Postgres theo batch",
						"Nâng lên `ISOLATION LEVEL SERIALIZABLE` để SSI tự điều phối thứ tự ghi nên các request không còn phải chờ row lock, lỗi 40001 sẽ rất hiếm gặp",
						"Thêm nhiều Read Replica và route các lệnh `UPDATE inventory` theo round-robin sang chúng để chia đều tải ghi",
						"Xoá hết Index phụ trên bảng `inventory` để `UPDATE` không còn cần khoá dòng và chạy song song hoàn toàn",
					],
					"answer": 0,
					"explain": "Read Replica chỉ xử lý `SELECT`, mọi `UPDATE` vẫn dồn về 1 Primary và tranh chấp cùng 1 row lock. Tách 1 SKU nóng thành N bucket rows (hoặc Redis atomic decrement + DB ledger) giúp phân tán contention trên nhiều dòng.",
				},
			],
		},
	],
}

SPEC["topics"] = [
	"Index & Query Plan",
	"MVCC & Vacuum",
	"Transaction, Isolation & Lock",
	"Concurrency Patterns (Oversell/Queue)",
	"Schema, Constraint & Types",
	"Search & JSONB",
	"Scale, Replication & HA",
	"Migration, Ops & Outbox/CDC",
]

from pg_cases import DEEPS as _EXTRA_DEEPS  # noqa: E402
from pg_labs import LABS as _LABS  # noqa: E402

SPEC["deeps"] = SPEC["deeps"] + _EXTRA_DEEPS
SPEC["labs"] = _LABS

import pg_extra as _x  # noqa: E402

SPEC["lessons"] = SPEC["lessons"] + _x.LESSONS
SPEC["shorts"] = SPEC["shorts"] + _x.SHORTS
SPEC["facts"] = SPEC["facts"] + _x.FACTS
SPEC["quizzes"] = SPEC["quizzes"] + _x.QUIZZES
SPEC["twists"] = SPEC["twists"] + _x.TWISTS
SPEC["whynots"] = SPEC["whynots"] + _x.WHYNOTS
SPEC["interviews"] = SPEC["interviews"] + _x.INTERVIEWS
SPEC["topic_drills"] = SPEC["topic_drills"] + _x.DRILLS
SPEC["deeps"] = SPEC["deeps"] + _x.DEEPS
SPEC["labs"] = SPEC["labs"] + _x.LABS
