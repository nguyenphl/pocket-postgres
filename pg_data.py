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
			"scenario": "Sau khi xoá 10 triệu dòng cũ bằng DELETE, query SELECT đơn giản vẫn chậm gấp 5 lần và kích thước bảng trên ổ đĩa không giảm!",
			"options": [
				"Dead tuples gây Table Bloat; chạy VACUUM (hoặc pg_repack) và cân nhắc Partitioning để DROP theo tháng",
				"Khởi động lại Postgres để xoá cache RAM là tự hết",
				"Tăng max_connections lên 2000 để chạy song song nhanh hơn",
				"Đổi toàn bộ cột sang TEXT để giảm ép kiểu",
			],
			"answer": 0,
			"why": "DELETE chỉ đánh dấu xmax chứ không trả dung lượng cho OS ngay; nếu lượng dead tuple lớn, index/heap bị loãng (bloat).",
			"interview_say": "Do MVCC để lại dead tuples gây bloat; ngắn hạn chạy VACUUM/pg_repack, dài hạn dùng Range Partitioning để DROP PARTITION tức thì.",
		},
		{
			"scenario": "Đột ngột CPU DB bình thường nhưng toàn bộ API báo lỗi 'sorry, too many clients already' khi traffic tăng vọt.",
			"options": [
				"Chạm trần max_connections do app mở connection trực tiếp; đặt PgBouncer Transaction Pooling",
				"Thiếu index B-Tree trên bảng users",
				"Autovacuum đang chạy chiếm hết kết nối",
				"Ổ đĩa bị đầy WAL log",
			],
			"answer": 0,
			"why": "Mỗi pod/container mở pool riêng vượt quá max_connections của Postgres; PgBouncer gom hàng nghìn client vào vài chục backend process.",
			"interview_say": "Dùng PgBouncer transaction pooling để multiplex kết nối và giới hạn pool mỗi service.",
		},
		{
			"scenario": "User vừa cập nhật avatar xong (POST /profile) nhưng F5 trang lại thấy ảnh cũ trong 1 giây đầu.",
			"options": [
				"Read Replica Replication Lag; cần route read-after-write về Primary hoặc dùng session pinning",
				"WAL chưa flush xuống ổ đĩa nên mất dữ liệu",
				"B-Tree index bị hỏng cần REINDEX",
				"Deadlock xảy ra giữa SELECT và UPDATE",
			],
			"answer": 0,
			"why": "Ghi vào Primary nhưng lệnh GET kế tiếp đọc từ Async Read Replica chưa kịp replay WAL.",
			"interview_say": "Áp dụng read-your-own-writes: các request ngay sau mutation trong N giây đọc từ Primary.",
		},
		{
			"scenario": "EXPLAIN ANALYZE cho thấy ước lượng rows=5 nhưng actual rows=800.000 nên Postgres chọn Nested Loop chạy mất 12 giây.",
			"options": [
				"Thống kê pg_statistic bị cũ; chạy ANALYZE (và kiểm tra correlation giữa 2 cột bằng CREATE STATISTICS)",
				"Đổi Nested Loop bằng cách tắt toàn bộ Index",
				"Tăng max_connections lên gấp đôi",
				"Chuyển sang Read Uncommitted",
			],
			"answer": 0,
			"why": "Planner dựa vào pg_statistic; sai lệch số dòng làm chọn nhầm Nested Loop thay vì Hash Join.",
			"interview_say": "Chạy ANALYZE cập nhật histogram, hoặc tạo Extended Statistics nếu 2 cột phụ thuộc nhau.",
		},
		{
			"scenario": "Bạn chạy ALTER TABLE orders ADD CONSTRAINT fk_user FOREIGN KEY (user_id) REFERENCES users(id) trên bảng 80 triệu dòng giờ cao điểm -> toàn bộ checkout đứng hình!",
			"options": [
				"Cancel lệnh ngay, thêm NOT VALID (lock vài ms) rồi chạy VALIDATE CONSTRAINT (không chặn INSERT/UPDATE)",
				"Tăng work_mem lên 4GB để validate nhanh hơn",
				"Chạy VACUUM FULL trước khi thêm FK",
				"Tắt WAL để giảm thời gian khoá bảng",
			],
			"answer": 0,
			"why": "ADD CONSTRAINT mặc định giữ ShareRowExclusive/AccessExclusive quét toàn bảng; NOT VALID + VALIDATE tách pha kiểm tra dữ liệu cũ ra khỏi lock ghi.",
			"interview_say": "Với Senior migration 0-downtime, mọi CHECK/FK constraint trên bảng lớn phải đi qua NOT VALID + VALIDATE CONSTRAINT kèm lock_timeout.",
		},
		{
			"scenario": "Hệ thống đặt phòng họp thi thoảng bị 2 nhân viên đặt trùng cùng 1 phòng vào cùng khung giờ khi bấm nút cùng mili-giây!",
			"options": [
				"Dùng cột tsrange + EXCLUDE USING gist (room_id WITH =, during WITH &&) để chặn trùng ở mức DB",
				"Đổi cột thời gian từ TIMESTAMPTZ sang VARCHAR",
				"Thêm B-Tree index bình thường trên (room_id, start_at)",
				"Dùng pg_trgm trên cột tên phòng",
			],
			"answer": 0,
			"why": "B-Tree chỉ kiểm tra trùng giá trị y hệt (=), không chặn được khoảng giao nhau (overlap). GiST + EXCLUDE chặn overlap nguyên tử ở tầng DB.",
			"interview_say": "Dùng Postgres Range Type (tsrange) kết hợp EXCLUDE USING gist với toán tử && để loại bỏ hoàn toàn double-booking.",
		},
		{
			"scenario": "Chức năng tìm kiếm `WHERE email ILIKE '%nguyen%'` trên bảng 5 triệu user chạy mất 3.5 giây dù đã có B-Tree index trên cột email!",
			"options": [
				"B-Tree không dùng được cho wildcard đầu '%'; cài pg_trgm và tạo GIN index (gin_trgm_ops)",
				"Đổi email từ VARCHAR sang TEXT là tự nhanh",
				"Chạy VACUUM FULL mỗi ngày",
				"Thay ILIKE bằng NOT IN",
			],
			"answer": 0,
			"why": "B-Tree sắp xếp từ trái sang phải nên chỉ hỗ trợ tiền tố ('nguyen%'), không hỗ trợ '%nguyen%'. Extension pg_trgm tách trigram kết hợp GIN xử lý cực nhanh.",
			"interview_say": "Bật pg_trgm + GIN (gin_trgm_ops) để tăng tốc ILIKE '%...%' ngay trên Postgres mà chưa cần dựng Elasticsearch.",
		},
	],
	"deeps": [
		{
			"id": "pgd1",
			"title": "Case Study: Tối ưu truy vấn chậm từ 4.2s xuống 8ms bằng EXPLAIN (ANALYZE, BUFFERS)",
			"sections": [
				("1. Triệu chứng", "Endpoint lấy 20 đơn hàng mới nhất của user_id=42 có status='PAID' tốn 4.2s khi bảng orders đạt 30 triệu dòng."),
				("2. Đọc EXPLAIN", "Thấy Seq Scan trên orders (Buffers: shared read=180.000) và Sort Method: external merge Disk vì WHERE có status='PAID' nhưng index chỉ có trên (created_at)."),
				("3. Xử lý chuẩn", "Tạo Partial Composite Index: WHERE status='PAID' trên (user_id, created_at DESC) INCLUDE (total_amount), đồng thời đổi OFFSET sang Keyset pagination."),
				("4. Kết quả", "Chuyển thành Index Only Scan, Buffers hit=4, latency giảm từ 4.200ms xuống ~6ms."),
			],
			"code": "CREATE INDEX CONCURRENTLY idx_orders_user_paid\nON orders (user_id, created_at DESC) INCLUDE (total_amount)\nWHERE status = 'PAID';",
			"qa_q": "Tại sao phải thêm CONCURRENTLY khi tạo index trên production?",
			"qa_a": "Vì CREATE INDEX thường sẽ giữ ShareLock chặn toàn bộ INSERT/UPDATE/DELETE trên bảng; CONCURRENTLY cho phép ghi bình thường trong lúc dựng index.",
		},
		{
			"id": "pgd2",
			"title": "Case Study: Thiết kế trừ tồn kho Flash Sale không âm & không Deadlock",
			"sections": [
				("1. Sai lầm phổ biến", "App đọc SELECT stock FROM items -> kiểm tra >= qty -> UPDATE stock = stock - qty. Dưới Read Committed, 2 request đọc cùng lúc gây Race Condition bán âm kho."),
				("2. Cách 1 (Atomic UPDATE)", "Dùng 1 câu SQL nguyên tử kiểm tra điều kiện ngay trong WHERE: UPDATE items SET stock = stock - $1 WHERE id = $2 AND stock >= $1 RETURNING stock."),
				("3. Cách 2 (Nhiều sản phẩm trong giỏ)", "Khi 1 đơn trừ nhiều SKU, sort danh sách sku_id tăng dần trước khi SELECT ... FOR UPDATE để loại bỏ hoàn toàn vòng tròn chờ Deadlock."),
			],
			"code": "UPDATE inventory SET qty = qty - 1 WHERE sku_id = $1 AND qty >= 1 RETURNING qty;",
			"qa_q": "Có cần nâng isolation lên Serializable cho Flash Sale không?",
			"qa_a": "Thường không nên vì tỷ lệ retry serialization failure rất cao dưới tải lớn; Atomic UPDATE hoặc Pessimistic Lock theo thứ tự ID cho throughput ổn định hơn.",
		},
	],
	"quizzes": [
		{"id": "pgq1", "q": "Trong MVCC của Postgres, điều gì xảy ra khi 1 câu lệnh UPDATE chạy?", "options": ["Đánh dấu xmax dòng cũ và chèn phiên bản dòng mới", "Ghi đè trực tiếp lên vùng nhớ cũ và khoá toàn bảng", "Chỉ ghi vào RAM, không ghi WAL", "Xoá ngay dòng cũ khỏi file trên đĩa"], "answer": 0, "explain": "Postgres không ghi đè tại chỗ; phiên bản cũ trở thành dead tuple chờ Autovacuum dọn."},
		{"id": "pgq2", "q": "Khi muốn Index-Only Scan không cần chạm vào Heap table, nên dùng gì?", "options": ["Covering Index với từ khoá INCLUDE (...)", "Tăng max_connections", "Dùng OFFSET thay cho WHERE", "Dùng HASH index cho mọi cột"], "answer": 0, "explain": "INCLUDE lưu thêm cột phụ ngay trong leaf node của B-Tree giúp trả kết quả trực tiếp từ Index."},
		{"id": "pgq3", "q": "Loại Index nào phù hợp nhất cho truy vấn JSONB (@>) hoặc Array trong Postgres?", "options": ["GIN", "BRIN", "Hash", "B-Tree mặc định"], "answer": 0, "explain": "GIN (Generalized Inverted Index) lập chỉ mục từng key/element bên trong JSONB hoặc Array."},
		{"id": "pgq4", "q": "Tại sao lệnh CREATE INDEX trên bảng production đang chạy lại rất nguy hiểm nếu thiếu CONCURRENTLY?", "options": ["Chặn mọi thao tác ghi INSERT/UPDATE/DELETE suốt thời gian tạo index", "Tự động xoá dữ liệu cũ hơn 30 ngày", "Làm tắt Autovacuum vĩnh viễn", "Chuyển toàn bộ bảng sang Unlogged"], "answer": 0, "explain": "CREATE INDEX mặc định giữ ShareLock, chặn mọi writer cho đến khi dựng xong index."},
		{"id": "pgq5", "q": "Để xây dựng Worker Queue trên Postgres mà các worker không giành giật cùng 1 row, dùng cú pháp nào?", "options": ["FOR UPDATE SKIP LOCKED", "READ UNCOMMITTED", "VACUUM FULL", "ORDER BY RANDOM()"], "answer": 0, "explain": "SKIP LOCKED bỏ qua các dòng đang bị transaction khác giữ lock."},
		{"id": "pgq6", "q": "Vì sao không nên lạm dụng OFFSET 500000 cho phân trang sâu?", "options": ["Postgres vẫn phải quét và đếm đủ 500.000 dòng trước khi bỏ đi", "OFFSET chỉ hoạt động với JSONB", "OFFSET tự khoá bảng ở mức AccessExclusive", "OFFSET bỏ qua câu lệnh ORDER BY"], "answer": 0, "explain": "Keyset pagination (WHERE id < last_id LIMIT 20) nhảy thẳng qua B-Tree trong O(log N)."},
		{"id": "pgq7", "q": "Điều gì xảy ra nếu `SELECT * FROM users WHERE id NOT IN (SELECT owner_id FROM tasks)` khi `tasks.owner_id` có 1 giá trị NULL?", "options": ["Trả về 0 dòng (tập rỗng)", "Bỏ qua NULL và trả về bình thường", "Báo lỗi syntax SQL", "Trả về toàn bộ bảng users"], "answer": 0, "explain": "Trong logic 3 giá trị SQL, so sánh với NULL ra UNKNOWN nên toàn bộ điều kiện NOT IN thành false/unknown. Hãy dùng NOT EXISTS."},
		{"id": "pgq8", "q": "Để tránh lỗi Dual-Write giữa Postgres và Kafka khi tạo đơn hàng, pattern chuẩn nhất là gì?", "options": ["Transactional Outbox (ghi bảng outbox cùng DB tx) + CDC/Debezium", "Gọi Kafka producer trước rồi mới BEGIN TRANSACTION", "Dùng cron quét toàn bảng mỗi giây", "Tắt WAL trên Postgres"], "answer": 0, "explain": "Ghi cùng 1 DB transaction đảm bảo atomicity; Debezium đọc Logical WAL đẩy sang Kafka an toàn."},
		{"id": "pgq9", "q": "Cách thêm CHECK/FOREIGN KEY constraint trên bảng 100 triệu dòng đang chạy production mà không chặn ghi?", "options": ["ADD CONSTRAINT ... NOT VALID rồi chạy VALIDATE CONSTRAINT", "Chạy thẳng ALTER TABLE ADD CONSTRAINT trong giờ cao điểm", "Dùng VACUUM FULL trước rồi ADD CONSTRAINT", "Đổi isolation level sang Read Uncommitted"], "answer": 0, "explain": "NOT VALID chỉ khoá metadata tích tắc; VALIDATE CONSTRAINT chỉ dùng ShareUpdateExclusiveLock cho phép đọc/ghi bình thường."},
		{"id": "pgq10", "q": "Extension & Index nào của Postgres giúp tăng tốc câu truy vấn `WHERE name ILIKE '%coffee%'`?", "options": ["pg_trgm + GIN (gin_trgm_ops)", "B-Tree mặc định", "BRIN", "Hash Index"], "answer": 0, "explain": "pg_trgm tách chuỗi thành các cụm 3 ký tự (trigram) để GIN index hỗ trợ cả wildcard ở đầu."},
		{"id": "pgq11", "q": "So sánh lưu trữ giữa Postgres và MySQL InnoDB: điểm khác biệt cốt lõi là gì?", "options": ["Postgres tách riêng Heap Table và Index trỏ qua ctid; InnoDB lưu dữ liệu ngay trong Clustered Index theo PK", "Postgres không hỗ trợ MVCC còn MySQL có", "MySQL không có WAL/Redo Log", "Postgres chỉ lưu dữ liệu dạng JSON"], "answer": 0, "explain": "Vì tách Heap + ctid, Secondary Index trong Postgres không bị phình theo kích thước Primary Key như InnoDB."},
	],
	"interviews": [
		{
			"q": "Khi một câu query trên Postgres đột nhiên chậm hẳn trên production, quy trình điều tra của bạn là gì?",
			"rubric": [
				("Kiểm tra query đang chạy / lock", ["pg_stat_activity", "lock", "blocking", "idle in transaction"]),
				("Chạy EXPLAIN (ANALYZE, BUFFERS)", ["explain", "analyze", "buffers", "seq scan", "estimated", "actual"]),
				("Kiểm tra bloat / vacuum / index", ["vacuum", "bloat", "analyze", "index", "concurrently"]),
			],
			"model_answer": "1) Kiểm tra pg_stat_activity xem có lock blocking hoặc transaction treo (idle in transaction) không. 2) Chạy EXPLAIN (ANALYZE, BUFFERS) so sánh estimated vs actual rows và xem có Seq Scan hay temp disk sort. 3) Kiểm tra bloat/Autovacuum và bổ sung Index (CONCURRENTLY) hoặc chỉnh work_mem / query sargable.",
		},
		{
			"q": "Giải thích MVCC trong Postgres và tại sao cần Autovacuum?",
			"rubric": [
				("Phiên bản dòng xmin/xmax", ["xmin", "xmax", "version", "phiên bản", "append", "mới"]),
				("Reader không chặn Writer", ["reader", "writer", "block", "chặn", "chọn"]),
				("Dọn dead tuple / chống bloat & wraparound", ["dead tuple", "bloat", "wraparound", "xid", "vacuum"]),
			],
			"model_answer": "MVCC giữ nhiều phiên bản của cùng 1 dòng qua xmin/xmax: UPDATE đánh dấu xmax bản cũ và tạo bản mới, nhờ đó SELECT không chặn writer và ngược lại. Tuy nhiên bản cũ trở thành dead tuple nên cần Autovacuum dọn dẹp để tránh Table Bloat và Transaction ID wraparound.",
		},
		{
			"q": "Bạn cần đổi tên cột hoặc thêm cột NOT NULL trên bảng 100 triệu dòng đang chạy rolling deploy không downtime — làm từng bước thế nào?",
			"rubric": [
				("Expand & Contract (thêm cột mới, dual-write)", ["expand", "contract", "dual", "song song", "cột mới", "backfill"]),
				("NOT VALID + VALIDATE CONSTRAINT + lock_timeout", ["not valid", "validate", "lock_timeout"]),
				("Tạo index CONCURRENTLY", ["concurrently", "batch"]),
			],
			"model_answer": "Áp dụng Expand & Contract: 1) Đặt lock_timeout, thêm cột mới (nullable) + tạo index CONCURRENTLY. 2) Deploy code ghi song song 2 cột (hoặc trigger), backfill dữ liệu cũ theo batch nhỏ. 3) Thêm CHECK (col IS NOT NULL) NOT VALID rồi VALIDATE CONSTRAINT. 4) Chuyển code đọc cột mới và xoá cột cũ ở release sau.",
		},
		{
			"q": "So sánh điểm khác biệt cốt lõi về kiến trúc lưu trữ và MVCC giữa PostgreSQL và MySQL (InnoDB)?",
			"rubric": [
				("Heap Table + ctid vs Clustered Index theo PK", ["heap", "ctid", "clustered", "primary key", "secondary"]),
				("Append-only Tuple (xmin/xmax + Vacuum) vs Undo Log", ["xmin", "xmax", "vacuum", "undo", "append"]),
				("Process-per-connection vs Thread-per-connection", ["process", "thread", "pgbouncer"]),
			],
			"model_answer": "1) Lưu trữ: InnoDB dùng Clustered Index (dữ liệu nằm ngay trong lá PK nên PK lớn làm phình Secondary Index), còn Postgres dùng Heap Table tách riêng và mọi Index trỏ qua `ctid`. 2) MVCC: InnoDB sửa tại chỗ và đẩy bản cũ vào Undo Log, còn Postgres ghi tuple mới (`xmin/xmax`) nên cần Autovacuum dọn dead tuples. 3) Kết nối: Postgres dùng process-per-connection (nên cần PgBouncer), MySQL dùng thread-per-connection.",
		},
	],
	"facts": [
		{"kind": "FACT", "title": "COUNT(*) chậm hơn bạn nghĩ", "body": "Do MVCC, Postgres không lưu tổng số dòng toàn cục mà phải đếm những dòng nhìn thấy được trong transaction hiện tại -> COUNT(*) trên bảng lớn tốn Seq/Index-Only Scan.", "tip": "Nếu chỉ cần số gần đúng (vd: dashboard), đọc reltuples từ pg_class cực nhanh (~0ms)!"},
		{"kind": "FACT", "title": "JSONB nhanh hơn JSON thường", "body": "JSON lưu nguyên văn text và phải parse lại mỗi lần query; JSONB lưu dạng nhị phân đã parse và hỗ trợ index GIN cực nhanh.", "tip": "Luôn chọn JSONB trừ khi bắt buộc phải giữ nguyên thứ tự key và khoảng trắng gốc."},
		{"kind": "TIP", "title": "Đặt statement_timeout & lock_timeout", "body": "Một lệnh ALTER TABLE ADD COLUMN bình thường chỉ mất 1ms, nhưng nếu phải xếp hàng chờ 1 SELECT chạy chậm thì nó sẽ giữ AccessExclusiveLock chặn toàn bộ app phía sau!", "tip": "Luôn chạy SET lock_timeout = '3s' trước khi migrate schema trên production."},
		{"kind": "FACT", "title": "TOAST tự nén dữ liệu lớn > 2KB", "body": "Mỗi page Postgres mặc định 8KB. Nếu 1 cột text/jsonb vượt ~2KB, TOAST tự nén và đẩy sang bảng phụ out-of-line nên SELECT không đụng tới cột đó sẽ rất nhanh.", "tip": "Chỉ SELECT đúng cột cần dùng, tránh SELECT * kéo theo dữ liệu TOAST nặng."},
		{"kind": "TIP", "title": "UUIDv4 gây phân mảnh B-Tree Index", "body": "UUIDv4 ngẫu nhiên làm mỗi INSERT nhảy lung tung khắp B-Tree -> cache miss liên tục. UUIDv7 (có timestamp ở đầu) giữ thứ tự chèn tuần tự như BIGINT.", "tip": "Nếu dùng UUID làm PK trên Postgres, hãy ưu tiên UUIDv7 (hoặc uuidv7() từ Postgres 17/18)."},
		{"kind": "FACT", "title": "VACUUM FULL khoá toàn bảng", "body": "VACUUM thường chạy nền không khoá app, nhưng chỉ tái sử dụng chỗ trống nội bộ. VACUUM FULL viết lại toàn bộ bảng để trả dung lượng cho OS nhưng giữ AccessExclusiveLock.", "tip": "Trên production muốn thu hồi dung lượng đĩa mà không downtime, hãy dùng pg_repack."},
		{"kind": "TIP", "title": "Trick fillfactor=80 cho bảng UPDATE nhiều", "body": "Nếu bảng hay UPDATE các cột không nằm trong Index, đặt `WITH (fillfactor = 80)` để chừa sẵn 20% trống trong mỗi page 8KB -> Postgres cập nhật ngay trong cùng page (HOT Update) cực nhanh và ít bloat!", "tip": "Kết hợp giảm Index thừa để tối đa hoá tỷ lệ HOT Update (`n_tup_hot_upd` trong `pg_stat_user_tables`)."},
		{"kind": "FACT", "title": "synchronous_commit = local vs on vs remote_apply", "body": "Nếu set `synchronous_commit = off` cho log không quan trọng, throughput ghi tăng gấp 3–5 lần (vì không chờ fsync WAL) và nếu crash chỉ mất tối đa ~0.6s gần nhất chứ KHÔNG làm hỏng DB!", "tip": "Có thể set `SET LOCAL synchronous_commit = off` ngay trong 1 transaction ghi audit/telemetry không quá nhạy cảm."},
		{"kind": "FACT", "title": "TEXT và VARCHAR(n) trong Postgres nhanh y hệt nhau", "body": "Khác với một số DB cũ, Postgres lưu TEXT và VARCHAR bằng cùng 1 cấu trúc varlena bên dưới. Đặt VARCHAR(255) theo thói quen không hề giúp nhanh hơn TEXT!", "tip": "Dùng TEXT kết hợp CHECK (length(col) <= 255) nếu muốn dễ nới giới hạn sau này không cần ALTER TYPE."},
		{"kind": "TIP", "title": "Luôn dùng TIMESTAMPTZ thay cho TIMESTAMP", "body": "`TIMESTAMP` (without time zone) bỏ qua múi giờ rất dễ lệch giờ khi server chuyển UTC/local. `TIMESTAMPTZ` luôn chuẩn hoá lưu UTC nội bộ (vẫn 8 bytes!) và tự đổi theo timezone kết nối.", "tip": "Quy tắc vàng: mọi cột created_at/updated_at trên Postgres luôn là `TIMESTAMPTZ`."},
	],
	"whynots": [
		{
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
			"tag": "Index",
			"q": "Tại sao không đánh Index cho TẤT CẢ các cột để mọi query đều nhanh?",
			"physics": "Mỗi Index là 1 cây B-Tree riêng phải cập nhật mỗi lần INSERT/UPDATE/DELETE (write amplification), chiếm RAM shared_buffers (đẩy hot data ra khỏi cache), và quan trọng nhất: CHẶN tối ưu HOT Update của Postgres!",
			"senior": "Chỉ đánh index theo workload thực tế, ưu tiên Composite + Partial Index; kiểm tra định kỳ pg_stat_user_indexes để xoá index có idx_scan = 0.",
			"exception": "Bảng Read-only / Data Warehouse (chỉ load batch ban đêm) có thể đánh nhiều index thoải mái.",
		},
		{
			"tag": "MVCC",
			"q": "Tại sao COUNT(*) trên Postgres không trả về 0ms từ 1 biến đếm tổng?",
			"physics": "Vì MVCC! Tại cùng 1 mili-giây, Transaction A (mở trước) và Transaction B (mở sau) nhìn thấy số dòng sống (xmin/xmax) KHÁC NHAU. Một biến đếm toàn cục duy nhất sẽ phá vỡ tính Isolation.",
			"senior": "Dùng `pg_class.reltuples` cho số ước lượng trên dashboard, hoặc duy trì bảng counter/materialized view riêng nếu cần đếm chính xác tức thì.",
			"exception": "Nếu bảng nhỏ (< 50k rows) hoặc có Index-Only Scan sạch (visibility map all-visible), COUNT(*) vẫn rất nhanh.",
		},
		{
			"tag": "UUID",
			"q": "Tại sao không dùng UUIDv4 làm Primary Key cho tiện, hoặc SERIAL mãi?",
			"physics": "UUIDv4 ngẫu nhiên hoàn toàn -> mỗi INSERT nhảy vào 1 leaf page ngẫu nhiên của B-Tree, gây page split liên tục và cache miss đĩa cứng. Ngược lại SERIAL/BIGSERIAL lộ tổng số đơn hàng (business leak) và dễ trùng ID khi gộp nhiều shard.",
			"senior": "Dùng UUIDv7 (48-bit timestamp ở đầu + random): vừa duy nhất toàn cục (MSA/sharding), vừa tăng tuần tự nên chèn vào cuối B-Tree như BIGINT.",
			"exception": "Bảng nội bộ nhỏ hoặc không lộ ID ra API ngoài có thể dùng BIGINT GENERATED ALWAYS AS IDENTITY.",
		},
		{
			"tag": "Outbox/MQ",
			"q": "Tại sao không INSERT đơn hàng vào Postgres rồi gọi Kafka Producer ngay trong 1 API?",
			"physics": "Bài toán Dual-Write: Postgres COMMIT xong nhưng mạng chập chờn / pod crash ngay trước khi Kafka ACK -> mất event mãi mãi! Ngược lại nếu gọi Kafka trước rồi DB rollback -> phát event ma cho đơn hàng không tồn tại.",
			"senior": "Dùng Transactional Outbox: ghi bảng `outbox_events` trong CÙNG DB transaction với `orders`, rồi dùng Debezium đọc Logical Replication WAL đẩy sang Kafka.",
			"exception": "Dữ liệu telemetry/analytics chấp nhận mất 0.1% có thể bắn fire-and-forget không cần Outbox.",
		},
		{
			"tag": "Inbox/MSA",
			"q": "Đã có Outbox ở Producer rồi, tại sao Consumer vẫn cần Inbox Table?",
			"physics": "Debezium/Kafka đảm bảo At-Least-Once (giao ít nhất 1 lần). Khi Consumer xử lý xong logic nhưng crash trước khi commit offset Kafka, lần khởi động lại nó sẽ nhận ĐÚNG message đó lần nữa!",
			"senior": "Consumer lưu `inbox_messages (message_id PRIMARY KEY)` trong CÙNG transaction nghiệp vụ -> INSERT trùng PK tự rollback/skip an toàn 100% (Idempotent Consumer).",
			"exception": "Nếu thao tác nghiệp vụ tự nhiên đã idempotent (vd: `SET status = 'PAID'` với timestamp mới nhất), không cần bảng Inbox riêng.",
		},
		{
			"tag": "MSA/DB",
			"q": "Tại sao 5 Microservices không dùng chung 1 Database Postgres cho dễ JOIN?",
			"physics": "Shared DB tạo khớp nối ngầm (tight coupling): 1 service chạy query nặng hoặc giữ lock migration làm sập 4 service kia; không thể scale DB độc lập hay đổi schema mà không phối hợp deploy cả 5 team.",
			"senior": "Áp dụng Database-per-Service. Nếu cần tổng hợp dữ liệu từ nhiều service, dùng Event-Driven CQRS (chiếu view đọc riêng) hoặc API Composition.",
			"exception": "Modular Monolith (1 DB nhưng tách schema/module rạch ròi theo bounded context) hợp lý hơn MSA khi team còn nhỏ.",
		},
		{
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
						"WHERE EXTRACT(YEAR FROM created_at) = 2026 AND EXTRACT(MONTH FROM created_at) = 5",
						"WHERE to_char(created_at, 'YYYY-MM') = '2026-05'",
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
						"CREATE INDEX idx_o ON orders (created_at DESC, user_id, status);",
						"CREATE INDEX idx_o ON orders (user_id, created_at DESC, status, total_amount);",
						"CREATE INDEX idx_o ON orders (status, created_at DESC) INCLUDE (user_id);",
					],
					"answer": 0,
					"explain": "Quy tắc Equality trước (`user_id`, `status`), Range/Sort sau (`created_at DESC`), còn cột chỉ nằm ở `SELECT` (`id`, `total_amount`) đẩy vào `INCLUDE` để đạt Index-Only Scan mà không phình key ở branch nodes.",
				},
				{
					"id": "pgdr_1_3",
					"q": "Bảng `jobs` có 50 triệu dòng: 99.9% là `'DONE'`, chỉ ~5.000 dòng là `'PENDING'` cần worker quét mỗi giây. Giải pháp Index chuẩn Staff là gì?",
					"options": [
						"Partial Index: CREATE INDEX idx_jobs_pending ON jobs (created_at) WHERE status = 'PENDING';",
						"B-Tree Index thường trên (status, created_at) cho cả 50 triệu dòng",
						"Hash Index trên cột status",
						"BRIN Index trên cột status",
					],
					"answer": 0,
					"explain": "Partial Index chỉ lưu ~5.000 dòng `'PENDING'`, kích thước vài trăm KB nằm gọn trong RAM `shared_buffers`, lại KHÔNG bị cập nhật khi job chuyển sang `'DONE'` (giảm write amplification và giúp kích hoạt HOT update khi sửa payload).",
				},
				{
					"id": "pgdr_1_4",
					"q": "Vì sao câu truy vấn `WHERE lower(email) = 'an@example.com'` vẫn chạy Seq Scan dù cột `email` đã có `UNIQUE INDEX`?",
					"options": [
						"B-Tree trên `email` lưu chuỗi nguyên bản có phân biệt hoa/thường, không khớp biểu thức `lower(email)`",
						"UNIQUE INDEX không hỗ trợ toán tử `=` với chuỗi",
						"Postgres tự động bỏ qua index khi dùng chữ thường",
						"Cần chạy `VACUUM FULL` mới kích hoạt được index",
					],
					"answer": 0,
					"explain": "Muốn dùng index cho `lower(email)`, phải tạo Expression Index `CREATE UNIQUE INDEX idx_users_email_lower ON users (lower(email));` hoặc dùng kiểu `CITEXT` / case-insensitive ICU collation.",
				},
				{
					"id": "pgdr_1_5",
					"q": "Khi chạy `EXPLAIN (ANALYZE, BUFFERS)`, thấy `Index Only Scan` nhưng `Heap Fetches: 150000` (chậm gần bằng Index Scan). Nguyên nhân gốc là gì?",
					"options": [
						"Visibility Map chưa đánh dấu các page là `all-visible` vì bảng chưa được `VACUUM` kịp sau nhiều lần UPDATE/INSERT",
						"Index bị hỏng cấu trúc cần `DROP INDEX`",
						"`shared_buffers` quá lớn nên Postgres đọc nhầm Heap",
						"Do chưa có `ORDER BY` trong câu SELECT",
					],
					"answer": 0,
					"explain": "Index-Only Scan chỉ bỏ qua Heap khi Visibility Map xác nhận mọi tuple trong page đều visible với mọi transaction. Nếu page bị dirty do ghi nhiều mà Autovacuum chưa quét kịp, Postgres buộc phải nhảy vào Heap kiểm tra `xmin/xmax` (`Heap Fetches` tăng vọt).",
				},
			],
		},
		{
			"id": "drill_fts_trgm",
			"title": "Full-Text Search (tsvector, GIN, pg_trgm)",
			"summary": "Thiết kế search trong Postgres: Generated tsvector, websearch_to_tsquery, GIN vs GiST và pg_trgm cho ILIKE '%...%'.",
			"questions": [
				{
					"id": "pgdr_2_1",
					"q": "Khi nhận chuỗi tìm kiếm trực tiếp từ ô search của user cuối (có thể gõ ngoặc kép, dấu trừ, ký tự đặc biệt), hàm chuyển đổi tsquery nào an toàn nhất?",
					"options": [
						"websearch_to_tsquery('english', $1)",
						"to_tsquery('english', $1)",
						"phraseto_tsquery('english', $1) nối chuỗi bằng ||",
						"Ép kiểu trực tiếp $1::tsquery",
					],
					"answer": 0,
					"explain": "`to_tsquery` và `::tsquery` đòi hỏi cú pháp boolean nghiêm ngặt (`&`, `|`, `!`) — user gõ dấu cách hoặc ký tự lạ sẽ ném lỗi syntax 42601. `websearch_to_tsquery` hỗ trợ cú pháp Google (`\"cụm từ\" -loại_trừ OR ...`) và không bao giờ lỗi syntax.",
				},
				{
					"id": "pgdr_2_2",
					"q": "Cách chuẩn nhất từ PostgreSQL 12+ để cột `tsv` luôn đồng bộ với `title` và `body` mà không cần viết Trigger thủ công là gì?",
					"code": "ALTER TABLE docs ADD COLUMN tsv tsvector ...",
					"options": [
						"GENERATED ALWAYS AS (setweight(to_tsvector('english', coalesce(title,'')), 'A') || setweight(to_tsvector('english', coalesce(body,'')), 'B')) STORED",
						"GENERATED ALWAYS AS (...) VIRTUAL",
						"DEFAULT to_tsvector('english', title || ' ' || body)",
						"Tạo Expression Index nhưng không có cột `tsv`, rồi gọi `to_tsvector` mà không cần `coalesce`",
					],
					"answer": 0,
					"explain": "Postgres hỗ trợ `GENERATED ALWAYS AS (...) STORED` cho cột `tsvector` (bắt buộc dùng `coalesce` để tránh NULL nuốt toàn bộ chuỗi khi nối `||`), tự động cập nhật khi INSERT/UPDATE và đánh `GIN (tsv)` trực tiếp.",
				},
				{
					"id": "pgdr_2_3",
					"q": "So sánh `GIN` và `GiST` index cho Full-Text Search (`tsvector`) trong Postgres, phát biểu nào ĐÚNG?",
					"options": [
						"GIN tra cứu nhanh hơn ~3x và chính xác 100%, nhưng INSERT/UPDATE chậm hơn; GiST cập nhật nhanh hơn nhưng là lossy index (phải recheck Heap)",
						"GiST luôn tìm kiếm nhanh hơn GIN ở mọi bảng lớn",
						"GIN chỉ dùng được cho `pg_trgm`, không dùng được cho `tsvector`",
						"GiST không hỗ trợ xếp hạng `ts_rank`",
					],
					"answer": 0,
					"explain": "GIN (Generalized Inverted Index) lưu trực tiếp danh sách TID theo từng lexeme nên lookup rất nhanh và không có false positive. GiST băm chữ ký (signature) cố định nên có thể va chạm (lossy), buộc Postgres recheck lại Heap.",
				},
				{
					"id": "pgdr_2_4",
					"q": "Truy vấn `SELECT * FROM products WHERE name ILIKE '%arabica%'` đang Seq Scan. Index nào giải quyết triệt để mà không cần sửa câu SQL?",
					"options": [
						"CREATE EXTENSION pg_trgm; CREATE INDEX idx_p_trgm ON products USING gin (name gin_trgm_ops);",
						"CREATE INDEX idx_p_btree ON products (lower(name) text_pattern_ops);",
						"CREATE INDEX idx_p_fts ON products USING gin (to_tsvector('simple', name));",
						"CREATE INDEX idx_p_hash ON products USING hash (name);",
					],
					"answer": 0,
					"explain": "`text_pattern_ops` chỉ hỗ trợ prefix (`LIKE 'arabica%'`), bó tay trước wildcard `%` ở đầu. `tsvector` tìm theo từ (token), không khớp chuỗi con bất kỳ giữa từ. Chỉ `pg_trgm` (`gin_trgm_ops`) băm trigram 3 ký tự mới index được `ILIKE '%arabica%'`.",
				},
				{
					"id": "pgdr_2_5",
					"q": "Khi dùng `pg_trgm`, tại sao câu `WHERE name ILIKE '%a%'` vẫn bị Seq Scan dù đã có `gin_trgm_ops`?",
					"options": [
						"Chuỗi tìm kiếm chỉ có 1 ký tự nên không tạo được trigram (3 ký tự) có tính chọn lọc để tra GIN index",
						"Toán tử `ILIKE` không hỗ trợ 1 ký tự",
						"`pg_trgm` chỉ hoạt động với `LIKE` phân biệt hoa thường",
						"Cần bật `SET enable_seqscan = off` vĩnh viễn trên production",
					],
					"answer": 0,
					"explain": "`pg_trgm` tách chuỗi thành các cụm 3 ký tự (trigram). Với mẫu quá ngắn (1–2 ký tự) hoặc toàn ký tự phổ biến, index không trích xuất được trigram đủ chọn lọc nên Planner chọn Seq Scan.",
				},
			],
		},
		{
			"id": "drill_range_exclude",
			"title": "Range Types & EXCLUDE USING gist",
			"summary": "Chống trùng lịch bằng tstzrange [), btree_gist, partial EXCLUDE và các CHECK toàn vẹn.",
			"questions": [
				{
					"id": "pgdr_3_1",
					"q": "Tại sao thiết kế bảng `bookings` nên dùng `tstzrange` chuẩn nửa mở `'[)'` thay vì khoảng đóng `'[]'`?",
					"code": "during tstzrange NOT NULL -- mặc định '[)'",
					"options": [
						"Để hai lịch liên tiếp `[10:00, 11:00)` và `[11:00, 12:00)` chạm nhau ở 11:00 không bị tính là overlap (`&&` = false)",
						"Vì Postgres không hỗ trợ kiểu khoảng đóng `'[]'` cho `tstzrange`",
						"Khoảng nửa mở `'[)'` chiếm ít dung lượng đĩa hơn một nửa so với `'[]'`",
						"Để tự động chuyển đổi múi giờ sang `tsrange`",
					],
					"answer": 0,
					"explain": "Với khoảng đóng `[10:00, 11:00]` và `[11:00, 12:00]`, điểm `11:00` thuộc cả hai khoảng nên `&&` trả về `true` (báo trùng). Khoảng nửa mở `[)` bao gồm đầu mút trái, loại trừ đầu mút phải nên hai ca liên tiếp khớp khít.",
				},
				{
					"id": "pgdr_3_2",
					"q": "Khi tạo `EXCLUDE USING gist (room_id WITH =, during WITH &&)`, Postgres báo lỗi `data type bigint has no default operator class for access method \"gist\"`. Thiếu gì?",
					"options": [
						"Chưa cài `CREATE EXTENSION btree_gist;`",
						"Phải đổi `room_id` sang kiểu `TEXT`",
						"Phải đổi `USING gist` thành `USING gin`",
						"Thiếu `PRIMARY KEY` trên `room_id`",
					],
					"answer": 0,
					"explain": "Mặc định GiST không có operator class cho các kiểu vô hướng như `BIGINT`, `INT`, `UUID`, `TEXT` với toán tử `=`. Extension `btree_gist` bổ sung các operator class đó để ghép chung với `tstzrange` trong 1 GiST index.",
				},
				{
					"id": "pgdr_3_3",
					"q": "Chuyện gì xảy ra nếu viết `EXCLUDE USING gist (room_id WITH =, during WITH &&)` mà QUÊN điều kiện `WHERE (status <> 'cancelled')`?",
					"options": [
						"Đơn đặt phòng đã huỷ (`cancelled`) vẫn giữ chặt khung giờ trong GiST index, không ai đặt lại được giờ đó",
						"Postgres tự động bỏ qua các dòng có `status = 'cancelled'`",
						"Constraint không thể tạo được nếu bảng có cột `status`",
						"Chỉ ảnh hưởng khi chạy `SELECT`, không ảnh hưởng `INSERT`",
					],
					"answer": 0,
					"explain": "Partial Exclusion Constraint (`WHERE (status <> 'cancelled')`) giúp loại bỏ các booking đã huỷ khỏi GiST index, cho phép người khác đặt lại khung giờ đó mà vẫn lưu lịch sử đơn huỷ.",
				},
				{
					"id": "pgdr_3_4",
					"q": "CHECK constraint nào bắt buộc nên đi kèm cột `during tstzrange` để tránh dữ liệu rác (`empty` hoặc đầu >= cuối)?",
					"options": [
						"CHECK (NOT isempty(during) AND lower(during) < upper(during))",
						"CHECK (during IS NOT NULL AND length(during) > 0)",
						"CHECK (lower(during) <= upper(during))",
						"CHECK (during && tstzrange(now(), now()))",
					],
					"answer": 0,
					"explain": "Trong Postgres, `'empty'::tstzrange` là một giá trị hợp lệ nhưng không có ý nghĩa đặt lịch, và `tstzrange(t1, t1, '[]')` có `lower = upper`. `NOT isempty(during) AND lower(during) < upper(during)` chặn cả hai trường hợp này.",
				},
				{
					"id": "pgdr_3_5",
					"q": "Nếu legacy API bắt buộc bảng có 2 cột `start_at TIMESTAMPTZ, end_at TIMESTAMPTZ` nhưng vẫn muốn chống overlap bằng `EXCLUDE USING gist`, cách nào sạch nhất?",
					"options": [
						"Thêm cột `during tstzrange GENERATED ALWAYS AS (tstzrange(start_at, end_at, '[)')) STORED` (hoặc dùng biểu thức `tstzrange(start_at, end_at, '[)') WITH &&` trực tiếp trong `EXCLUDE`)",
						"Viết `BEFORE INSERT` trigger dùng `SELECT COUNT(*)` kiểm tra trùng",
						"Đặt `UNIQUE (room_id, start_at, end_at)`",
						"Kiểm tra trùng ở tầng Application bằng Redis lock",
					],
					"answer": 0,
					"explain": "Trigger `SELECT COUNT(*)` bị Race Condition ở Read Committed; `UNIQUE (room_id, start_at, end_at)` không chặn được các khoảng giao nhau một phần (`10:00-12:00` vs `11:00-13:00`). Dùng expression hoặc Generated Stored Column `tstzrange` + `EXCLUDE USING gist` an toàn tuyệt đối.",
				},
			],
		},
		{
			"id": "drill_enum_constraints",
			"title": "Constraints & ENUM vs CHECK vs Lookup",
			"summary": "Chọn giữa ENUM, TEXT + CHECK và Lookup Table + FK; thêm constraint zero-downtime bằng NOT VALID.",
			"questions": [
				{
					"id": "pgdr_4_1",
					"q": "Nhược điểm lớn nhất của `CREATE TYPE status_enum AS ENUM (...)` khi vận hành sản phẩm dài hạn là gì?",
					"options": [
						"Không thể xoá (DROP) hoặc đổi thứ tự 1 giá trị ENUM trực tiếp; muốn bỏ phải tạo type mới và rewrite bảng",
						"ENUM tốn 64 bytes cho mỗi dòng nên rất nặng",
						"ENUM không thể đánh Index B-Tree được",
						"ENUM không hỗ trợ giá trị `NOT NULL`",
					],
					"answer": 0,
					"explain": "ENUM lưu gọn 4 bytes và đánh index bình thường, nhưng Postgres không hỗ trợ `ALTER TYPE ... DROP VALUE`. Khi business bỏ trạng thái cũ, migration rất cồng kềnh.",
				},
				{
					"id": "pgdr_4_2",
					"q": "Khi nào nên chọn **Lookup Table + FK** (`order_statuses(code, label_vi, sort_order, is_active)`) thay vì `TEXT + CHECK`?",
					"options": [
						"Khi cần gắn metadata (`label_vi`, `sort_order`, `is_active`) cho UI/API hoặc thêm trạng thái mới bằng DML (`INSERT`) không cần chạy DDL migration",
						"Khi bảng `orders` cần tiết kiệm 1 phép JOIN trong mọi câu SELECT *",
						"Khi danh sách giá trị là hằng số kỹ thuật vĩnh viễn không bao giờ đổi",
						"Vì `TEXT + CHECK` không thể kiểm tra tính hợp lệ lúc `INSERT`",
					],
					"answer": 0,
					"explain": "Lookup Table biến việc thêm/ẩn trạng thái (`is_active = false`), đổi nhãn hiển thị (`label_vi`), đổi thứ tự (`sort_order`) thành thao tác dữ liệu thuần tuý (0 DDL migration, 0 lock bảng lớn).",
				},
				{
					"id": "pgdr_4_3",
					"q": "Muốn thêm `CHECK (amount > 0)` lên bảng `payments` 100 triệu dòng ở production mà KHÔNG chặn đọc/ghi, thứ tự lệnh đúng là gì?",
					"options": [
						"1) `ALTER TABLE ... ADD CONSTRAINT chk_amt CHECK (amount > 0) NOT VALID;`  2) `ALTER TABLE ... VALIDATE CONSTRAINT chk_amt;`",
						"1) `ALTER TABLE ... ADD CONSTRAINT chk_amt CHECK (amount > 0);` trực tiếp",
						"1) `LOCK TABLE payments IN SHARE MODE;`  2) `ADD CONSTRAINT`",
						"Dùng `CREATE INDEX CONCURRENTLY` cho constraint `CHECK`",
					],
					"answer": 0,
					"explain": "`ADD CONSTRAINT ... CHECK` trực tiếp lấy `ACCESS EXCLUSIVE` lock và quét toàn bảng 100 triệu dòng -> sập API. Tách 2 bước: `NOT VALID` chỉ giữ lock ~2ms để áp dụng cho dòng ghi mới, sau đó `VALIDATE CONSTRAINT` chỉ cần `SHARE UPDATE EXCLUSIVE` lock nên không chặn SELECT/INSERT/UPDATE.",
				},
				{
					"id": "pgdr_4_4",
					"q": "So sánh `TEXT` và `VARCHAR(255)` trong PostgreSQL, nhận định nào chính xác?",
					"options": [
						"Cả hai dùng chung cấu trúc `varlena` bên dưới nên tốc độ đọc/ghi bằng nhau; `TEXT + CHECK (length(col) <= 255)` dễ nới độ dài hơn",
						"`VARCHAR(255)` luôn nhanh hơn `TEXT` vì cấp phát cố định 255 bytes trong RAM",
						"`TEXT` luôn bị đẩy ra TOAST ngoài bảng dù chuỗi chỉ dài 10 ký tự",
						"`VARCHAR(255)` có thể đánh B-Tree còn `TEXT` thì không",
					],
					"answer": 0,
					"explain": "Trong Postgres, `TEXT` và `VARCHAR(n)` đều dùng `varlena` (chỉ lưu đúng độ dài thực + header, chỉ đẩy sang TOAST khi vượt ngưỡng ~2KB). Dùng `TEXT` + `CHECK` dễ nới/đổi rule bằng `NOT VALID` -> `VALIDATE`.",
				},
				{
					"id": "pgdr_4_5",
					"q": "Một cột `phone TEXT` cho phép `NULL` nhưng nếu khác `NULL` thì không được trùng nhau. Cách ràng buộc nào chuẩn xác?",
					"options": [
						"`UNIQUE (phone)` (hoặc `CREATE UNIQUE INDEX CONCURRENTLY idx_phone ON users (phone) WHERE phone IS NOT NULL;`)",
						"`CHECK (phone IS UNIQUE)`",
						"`PRIMARY KEY (phone)`",
						"Dùng `EXCLUDE USING btree (phone WITH =)`",
					],
					"answer": 0,
					"explain": "Trong SQL chuẩn và Postgres, `UNIQUE` mặc định coi các giá trị `NULL` là khác nhau (`NULLS DISTINCT`), nên nhiều dòng có `phone IS NULL` vẫn hợp lệ. Dùng Partial Unique Index `WHERE phone IS NOT NULL` còn giúp index nhỏ hơn hẳn nếu đa số user chưa có SĐT.",
				},
			],
		},
		{
			"id": "drill_cte_plans",
			"title": "CTE, Subquery & Query Plans",
			"summary": "CTE inlining (PG 12+) vs MATERIALIZED, NOT IN null trap, Generic vs Custom Plan & 3 thuật toán Join.",
			"questions": [
				{
					"id": "pgdr_5_1",
					"q": "Từ PostgreSQL 12+, hành vi mặc định của CTE (`WITH x AS (...)`) khi được tham chiếu 1 lần và không có side-effect là gì?",
					"options": [
						"Planner tự động inline (gộp) CTE vào query chính để đẩy `WHERE`/`LIMIT` xuống và dùng Index, trừ khi ghi rõ `AS MATERIALIZED`",
						"CTE luôn tạo bảng tạm trên đĩa (temp table) và chặn tối ưu hoá",
						"CTE luôn thực thi song song trên nhiều worker bất kể kích thước",
						"CTE chỉ chạy được trong `SELECT`, không dùng được với `UPDATE`/`DELETE`",
					],
					"answer": 0,
					"explain": "Trước PG 12, CTE là optimization fence (luôn materialize). Từ PG 12+, CTE không có side-effect và được gọi 1 lần sẽ được inline mặc định; ta dùng `AS MATERIALIZED` khi cố tình muốn tính 1 lần hoặc chặn pushdown.",
				},
				{
					"id": "pgdr_5_2",
					"q": "Tại sao `SELECT * FROM users WHERE id NOT IN (SELECT user_id FROM banned_users)` trả về **0 dòng** dù bảng `users` có 1 triệu người?",
					"options": [
						"Bảng `banned_users` có ít nhất 1 dòng `user_id IS NULL`; trong logic 3 giá trị, `id NOT IN (1, NULL)` luôn trả về `UNKNOWN`",
						"`NOT IN` chỉ hoạt động với cột `TEXT`, không chạy với `BIGINT`",
						"Postgres giới hạn `NOT IN` tối đa 1.000 phần tử",
						"Thiếu `ORDER BY` trong subquery",
					],
					"answer": 0,
					"explain": "`x NOT IN (a, NULL)` tương đương `x <> a AND x <> NULL`, mà `x <> NULL` là `UNKNOWN` -> toàn bộ biểu thức `WHERE` thành `UNKNOWN` nên không dòng nào lọt qua. Luôn thay bằng `NOT EXISTS (...)` hoặc lọc `WHERE user_id IS NOT NULL`.",
				},
				{
					"id": "pgdr_5_3",
					"q": "Prepared Statement chạy 5 lần đầu 2ms (`Index Scan`), tới lần thứ 6 bỗng chậm 800ms (`Seq Scan`). Chuyện gì đã xảy ra?",
					"options": [
						"Lần 6 Postgres chuyển từ Custom Plan sang Generic Plan; cột bị lệch dữ liệu (skewed) khiến Generic Plan ước lượng chọn Seq Scan",
						"Từ lần 6 Postgres tự động xoá Index khỏi RAM",
						"Autovacuum chạy đúng vào lần thứ 6",
						"Connection bị chuyển sang Read Replica",
					],
					"answer": 0,
					"explain": "5 lần đầu dùng Custom Plan theo giá trị tham số cụ thể; từ lần 6 nếu chi phí ước lượng tương đương, Postgres chuyển sang Generic Plan. Với cột lệch nặng (99% `'PAID'`, 0.1% `'FAILED'`), dùng Partial Index hoặc `plan_cache_mode = force_custom_plan`.",
				},
				{
					"id": "pgdr_5_4",
					"q": "Trong `EXPLAIN (ANALYZE, BUFFERS)`, thuật toán Join nào phù hợp nhất khi nối 1 bảng nhỏ (100 dòng sau lọc) với 1 bảng lớn (50 triệu dòng có Index trên cột join)?",
					"options": [
						"Nested Loop Join (outer 100 dòng, inner Index Scan)",
						"Hash Join build hash table cho cả bảng 50 triệu dòng",
						"Merge Join sort cả 2 bảng từ đầu",
						"Cross Join rồi lọc ở bước cuối",
					],
					"answer": 0,
					"explain": "Nested Loop cực nhanh khi tập outer nhỏ và inner có Index (chỉ 100 lần tra B-Tree O(log N)). Hash Join hợp khi nối 2 tập vừa/lớn không có index; Merge Join hợp khi cả 2 đầu đã được sort sẵn (ví dụ qua Index).",
				},
				{
					"id": "pgdr_5_5",
					"q": "Trong `WITH RECURSIVE` duyệt cây danh mục, làm sao chống vòng lặp vô tận nếu dữ liệu bị lỗi A -> B -> A?",
					"options": [
						"Thêm điều kiện dừng `WHERE depth < 20` hoặc dùng mệnh đề `CYCLE id SET is_cycle USING path` (PG 14+)",
						"Đặt `LIMIT 20` ở câu `SELECT` bên ngoài CTE",
						"Dùng `UNION` thay cho `UNION ALL` là đủ trong mọi trường hợp",
						"Postgres tự phát hiện vòng lặp và dừng sau 3 bước",
					],
					"answer": 0,
					"explain": "Cẩn thận: nếu `depth` tăng mãi hoặc đường đi tạo chu trình, thêm `depth < 20` hoặc `CYCLE` (PG 14+) để cắt nhánh đệ quy ngay trong recursive term.",
				},
			],
		},
		{
			"id": "drill_isolation_mvcc",
			"title": "Isolation Levels & MVCC Anomalies",
			"summary": "Read Committed vs Repeatable Read vs Serializable, Lost Update, Write Skew & Vacuum xmin pinning.",
			"questions": [
				{
					"id": "pgdr_6_1",
					"q": "Ở mức mặc định **Read Committed**, 2 transaction chạy song song: đọc `balance = 100`, mỗi bên tự cộng thêm 50 ở app rồi `UPDATE SET balance = 150`. Kết quả là 150 thay vì 200. Đây là lỗi gì?",
					"options": [
						"Lost Update (cập nhật bị mất)",
						"Dirty Read (đọc dữ liệu chưa commit)",
						"Write Skew (lệch ghi trên 2 dòng khác nhau)",
						"Phantom Read trong cùng 1 câu SELECT",
					],
					"answer": 0,
					"explain": "Read Committed không cho phép Dirty Read, nhưng mỗi câu lệnh lấy snapshot mới nên 2 tx đọc cùng `100` và ghi đè lên nhau -> Lost Update. Giải pháp: `SET balance = balance + 50` hoặc `SELECT ... FOR UPDATE` hoặc `Repeatable Read`.",
				},
				{
					"id": "pgdr_6_2",
					"q": "Nếu đổi sang **Repeatable Read**, khi Tx1 và Tx2 cùng sửa **CÙNG 1 DÒNG** (Tx1 commit trước), điều gì xảy ra với Tx2?",
					"options": [
						"Tx2 bị abort với lỗi `ERROR: could not serialize access due to concurrent update` (SQLSTATE 40001) và app phải retry",
						"Tx2 âm thầm ghi đè kết quả của Tx1",
						"Tx2 tự động chạy lại câu UPDATE với giá trị mới của Tx1",
						"Postgres trả về `0 rows updated` mà không báo lỗi",
					],
					"answer": 0,
					"explain": "Ở Repeatable Read, Postgres dùng First-Committer-Wins cho row update: thấy dòng đã bị tx khác sửa sau thời điểm snapshot của Tx2 thì lập tức abort Tx2 với mã `40001` (`serialization_failure`).",
				},
				{
					"id": "pgdr_6_3",
					"q": "Quy định bệnh viện: luôn phải có ít nhất 1 bác sĩ trực. Hiện có A và B cùng trực. Tx1 rút A nghỉ (sau khi check thấy còn B); đồng thời Tx2 rút B nghỉ (sau khi check thấy còn A). Mức **Repeatable Read** có chặn được lỗi này không?",
					"options": [
						"Không! Đây là **Write Skew** trên 2 dòng khác nhau; chỉ **Serializable** (SSI) hoặc khoá chung (ví dụ khoá bảng/dòng ca trực `FOR UPDATE`) mới chặn được",
						"Có, Repeatable Read chặn mọi bất thường kể cả Write Skew",
						"Có, vì MVCC tự khoá toàn bảng khi có `COUNT(*)`",
						"Không cần Serializable, chỉ cần đổi sang Read Committed là hết",
					],
					"answer": 0,
					"explain": "Repeatable Read chỉ phát hiện xung đột khi 2 tx ghi vào CÙNG 1 dòng. Ở Write Skew, Tx1 sửa dòng A còn Tx2 sửa dòng B nên cả hai đều commit trót lọt -> mất sạch bác sĩ trực! Dùng `ISOLATION LEVEL SERIALIZABLE` (SSI) sẽ phát hiện rw-antidependency và abort 1 bên.",
				},
				{
					"id": "pgdr_6_4",
					"q": "Tại sao một transaction `BEGIN; SELECT ...` để quên không `COMMIT` (trạng thái `idle in transaction`) suốt 3 tiếng có thể làm cả hệ thống chậm dần?",
					"options": [
						"Nó ghim mốc `xmin` toàn cục, khiến `Autovacuum` KHÔNG THỂ dọn dead tuples mới phát sinh trên mọi bảng -> Table/Index Bloat tăng vọt",
						"Nó chiếm hết 100% dung lượng WAL log trên đĩa ngay lập tức",
						"Nó khoá toàn bộ thao tác `SELECT` của các user khác",
						"Nó tự động chuyển isolation level của toàn cluster sang Serializable",
					],
					"answer": 0,
					"explain": "MVCC phải giữ lại mọi phiên bản dòng cũ phát sinh sau `xmin` của transaction đang mở. Vì vậy `idle_in_transaction_session_timeout` là cấu hình bắt buộc trên production.",
				},
				{
					"id": "pgdr_6_5",
					"q": "Trong PostgreSQL, mức `READ UNCOMMITTED` hoạt động thực tế như thế nào?",
					"options": [
						"Hoạt động y hệt `READ COMMITTED` — Postgres không bao giờ cho phép Dirty Read",
						"Đọc được dữ liệu chưa commit của transaction khác đang chạy dở",
						"Khoá toàn bộ bảng khi đọc để đảm bảo dữ liệu mới nhất",
						"Báo lỗi cú pháp vì Postgres không có từ khoá `READ UNCOMMITTED`",
					],
					"answer": 0,
					"explain": "Postgres chấp nhận cú pháp `READ UNCOMMITTED` theo chuẩn SQL nhưng ánh xạ nội bộ thành `READ COMMITTED` nhờ kiến trúc MVCC.",
				},
			],
		},
		{
			"id": "drill_locks_deadlock",
			"title": "Locks, FOR UPDATE, SKIP LOCKED & Deadlock (Lock Ordering)",
			"summary": "Phá vỡ Circular Wait bằng Lock Ordering, bẫy ANY($1), lock_timeout, NOWAIT vs SKIP LOCKED.",
			"questions": [
				{
					"id": "pgdr_7_1",
					"q": "Vì sao câu `UPDATE inventory SET qty = qty - 1 WHERE id = ANY($1)` vẫn có thể gây Deadlock khi 2 request truyền cùng tập ID nhưng khác thứ tự (hoặc plan chọn Hash/Seq Scan)?",
					"options": [
						"Postgres không đảm bảo thứ tự khoá dòng trong `UPDATE ... WHERE id = ANY($1)`; phải khoá trước theo thứ tự cố định bằng CTE `SELECT id ... WHERE id = ANY($1) ORDER BY id FOR UPDATE`",
						"Vì `ANY($1)` tự động nâng cấp lên `ACCESS EXCLUSIVE` lock toàn bảng",
						"Vì `UPDATE` không lấy row lock ở Read Committed",
						"Chỉ cần sort mảng `$1` ở tầng app là 100% chắc chắn Postgres sẽ khoá đúng thứ tự đó",
					],
					"answer": 0,
					"explain": "Ngay cả khi mảng `$1` đã sort ở app, Planner có thể chọn Bitmap Heap Scan (theo thứ tự trang vật lý trên đĩa) hoặc Hash Join làm thứ tự chạm dòng khác nhau giữa các tx. Khoá tường minh trong CTE có `ORDER BY id FOR UPDATE` mới ép thứ tự acquire lock đồng nhất.",
				},
				{
					"id": "pgdr_7_2",
					"q": "Về mặt lý thuyết đồng thời, tại sao quy ước mọi transaction khoá dòng theo `ORDER BY id ASC` lại **triệt tiêu hoàn toàn Deadlock** giữa các lệnh đó?",
					"options": [
						"Nó phá vỡ điều kiện Circular Wait: đồ thị chờ (Wait-For Graph) trở thành đồ thị có hướng không chu trình (DAG)",
						"Vì Postgres sẽ chuyển sang chạy tuần tự từng transaction một",
						"Vì `ORDER BY id` làm Postgres bỏ qua row lock",
						"Vì nó giảm `deadlock_timeout` xuống 0ms",
					],
					"answer": 0,
					"explain": "Nếu một transaction chỉ có thể giữ lock `id = i` rồi xin thêm `id = j` với `j > i`, thì không bao giờ tồn tại chu trình `T1 -> T2 -> ... -> T1` trong Wait-For Graph.",
				},
				{
					"id": "pgdr_7_3",
					"q": "So sánh `FOR UPDATE NOWAIT` và `FOR UPDATE SKIP LOCKED`, cặp trường hợp sử dụng nào chuẩn nhất?",
					"options": [
						"`NOWAIT`: API cần fail-fast báo lỗi ngay (55P03) khi tài nguyên đang bận; `SKIP LOCKED`: Worker queue bỏ qua dòng đang bị worker khác giữ",
						"`NOWAIT`: Dùng cho job queue; `SKIP LOCKED`: Dùng cho API thanh toán để chờ đến lượt",
						"Cả hai đều chờ hết `lock_timeout` rồi mới trả lỗi",
						"`SKIP LOCKED` vẫn có thể gây Deadlock giữa các worker",
					],
					"answer": 0,
					"explain": "`NOWAIT` ném lỗi `55P03 (lock_not_available)` tức thì nếu dòng mục tiêu đang bị khoá. `SKIP LOCKED` lặng lẽ nhảy qua các dòng đang bị khoá để lấy dòng rảnh tiếp theo, giúp worker queue không bao giờ block nhau.",
				},
				{
					"id": "pgdr_7_4",
					"q": "Tại sao trong production nên đặt `SET LOCAL lock_timeout = '2s'` cho các migration DDL (`ALTER TABLE`) hoặc transaction nhạy cảm?",
					"options": [
						"Nếu `ALTER TABLE` (xin `ACCESS EXCLUSIVE`) phải chờ 1 query đọc đang chạy lâu, nó sẽ chặn toàn bộ `SELECT`/`INSERT` đến sau đứng xếp hàng sau nó -> `lock_timeout` ép nó huỷ sớm để không làm sập cả app",
						"Để Postgres tự động kill các query đang chạy quá 2 giây",
						"Để giảm thời gian chạy của Deadlock Detector xuống 2ms",
						"Để tắt hoàn toàn row-level lock trên bảng đó",
					],
					"answer": 0,
					"explain": "Hàng đợi lock trong Postgres là FIFO: 1 lệnh `ALTER TABLE` đứng chờ sẽ chặn sạch mọi `SELECT` mới phía sau! Đặt `lock_timeout` (kèm retry vòng lặp) giúp fail-fast an toàn thay vì gây Lock Queue Pile-up.",
				},
				{
					"id": "pgdr_7_5",
					"q": "Tham số `deadlock_timeout` (mặc định `1s`) có ý nghĩa chính xác là gì?",
					"options": [
						"Thời gian một transaction phải chờ lock trước khi Postgres kích hoạt bộ phát hiện Deadlock (Deadlock Detector) quét đồ thị chờ",
						"Thời gian tối đa một transaction được phép chạy trước khi bị kill",
						"Thời gian Postgres giữ row lock sau khi đã `COMMIT`",
						"Khoảng thời gian retry tự động sau khi gặp Deadlock",
					],
					"answer": 0,
					"explain": "Kiểm tra đồ thị chờ rất tốn CPU nếu chạy mỗi lần chờ lock. Vì đa số lock được nhả trong vài mili-giây, Postgres chỉ chạy Deadlock Detector sau khi 1 session chờ quá `deadlock_timeout` (mặc định 1s).",
				},
			],
		},
		{
			"id": "drill_oversell_atomic",
			"title": "Oversell & Atomic Update",
			"summary": "Chống bán quá tồn kho (Flash Sale), bẫy Read-Then-Write, Idempotency Key & kiểm tra số dư ví.",
			"questions": [
				{
					"id": "pgdr_8_1",
					"q": "Trong Flash Sale 5.000 req/s, câu SQL nào chống bán âm tồn kho (`oversell`) vừa nhanh vừa an toàn ở mức cô lập mặc định Read Committed?",
					"options": [
						"UPDATE inventory SET qty = qty - $2 WHERE sku_id = $1 AND qty >= $2 RETURNING qty;",
						"SELECT qty FROM inventory WHERE sku_id = $1; -- nếu đủ ở app thì chạy UPDATE qty = qty - $2",
						"LOCK TABLE inventory IN EXCLUSIVE MODE; rồi SELECT và UPDATE",
						"UPDATE inventory SET qty = qty - $2 WHERE sku_id = $1; rồi kiểm tra ở app nếu âm thì ROLLBACK",
					],
					"answer": 0,
					"explain": "Atomic conditional `UPDATE ... WHERE qty >= $2 RETURNING qty` gộp bước kiểm tra và trừ vào 1 lệnh duy nhất: Postgres tự lấy row lock, đánh giá lại `WHERE qty >= $2` trên phiên bản mới nhất sau khi tx trước commit, và trả về 0 dòng nếu hết hàng.",
				},
				{
					"id": "pgdr_8_2",
					"q": "Giả sử bảng `inventory` đã dùng Atomic `UPDATE`, nên gắn thêm ràng buộc nào ở tầng schema như lớp phòng thủ cuối cùng (Defense-in-Depth)?",
					"options": [
						"ALTER TABLE inventory ADD CONSTRAINT chk_qty_non_neg CHECK (qty >= 0);",
						"Tạo `UNIQUE INDEX` trên `(sku_id, qty)`",
						"Đặt `qty` kiểu `SMALLINT`",
						"Không cần constraint gì thêm vì `UPDATE` đã có `WHERE`",
					],
					"answer": 0,
					"explain": "`CHECK (qty >= 0)` đảm bảo dù bất kỳ đoạn code hay script sửa tay nào chạy nhầm `UPDATE inventory SET qty = qty - 1` thiếu `WHERE`, DB vẫn chặn đứng không bao giờ để tồn kho âm.",
				},
				{
					"id": "pgdr_8_3",
					"q": "Khi trừ tồn kho thành công nhưng API bị timeout mạng khiến client gửi lại đúng request thanh toán đó lần 2, làm sao tránh trừ kho 2 lần?",
					"options": [
						"Gửi kèm `idempotency_key` (hoặc `order_id` duy nhất), `INSERT INTO stock_reservations(order_id, ...) ON CONFLICT DO NOTHING RETURNING id` trong CÙNG transaction với `UPDATE inventory`",
						"Dùng `SELECT ... FOR UPDATE SKIP LOCKED` trên bảng `inventory`",
						"Tăng `lock_timeout` lên 30 giây",
						"Dùng `Repeatable Read` là tự động chống gửi trùng request",
					],
					"answer": 0,
					"explain": "Isolation level chỉ bảo vệ các tx chạy đồng thời, không chặn 2 request giống hệt nhau đến nối tiếp. Lưu `order_id` / `idempotency_key` với `UNIQUE` constraint trong cùng DB transaction đảm bảo dù retry 10 lần cũng chỉ trừ kho đúng 1 lần.",
				},
				{
					"id": "pgdr_8_4",
					"q": "1 đơn hàng cần trừ tồn kho của 3 SKU khác nhau `[sku_3, sku_1, sku_2]`. Viết thế nào để vừa không oversell vừa không Deadlock?",
					"options": [
						"Trong 1 transaction: CTE `SELECT sku_id FROM inventory WHERE sku_id = ANY($1) ORDER BY sku_id FOR UPDATE`, sau đó `UPDATE` kiểm tra đủ `qty >= req.qty` cho cả 3 dòng (thiếu 1 dòng -> ROLLBACK)",
						"Chạy 3 câu `UPDATE` riêng lẻ theo thứ tự mảng client gửi lên",
						"Dùng `FOR UPDATE SKIP LOCKED` để bỏ qua SKU đang bận",
						"Đặt `synchronous_commit = off` cho transaction trừ kho",
					],
					"answer": 0,
					"explain": "Khoá tất cả SKU liên quan theo thứ tự `ORDER BY sku_id` trước để triệt tiêu Deadlock, kiểm tra đủ số lượng cho toàn bộ giỏ hàng; nếu bất kỳ SKU nào thiếu hàng (`updated_count < expected_count`), `ROLLBACK` toàn bộ đơn.",
				},
				{
					"id": "pgdr_8_5",
					"q": "Với 1 SKU siêu hot (10.000 req/s dồn vào 1 dòng duy nhất trên `inventory`), hàng đợi row lock trên Postgres bị nghẽn cổ chai. Kiến trúc Senior/Staff để scale bước tiếp theo là gì?",
					"options": [
						"Chia nhỏ tồn kho thành nhiều bucket/shard row (vd: `sku_id` tách thành 16 sub-rows) hoặc giữ slot bằng Redis `DECRBY` rồi đồng bộ bất đồng bộ/batch về Postgres",
						"Đổi sang `ISOLATION LEVEL SERIALIZABLE` để chạy nhanh hơn",
						"Thêm 10 Read Replica để chia tải `UPDATE inventory`",
						"Xoá hết Index trên bảng `inventory` để `UPDATE` không cần khoá dòng",
					],
					"answer": 0,
					"explain": "Read Replica chỉ xử lý `SELECT`, mọi `UPDATE` vẫn dồn về 1 Primary và tranh chấp cùng 1 row lock. Tách 1 SKU nóng thành N bucket rows (hoặc Redis atomic decrement + DB ledger) giúp phân tán contention trên nhiều dòng.",
				},
			],
		},
	],
}
