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
			"title": "Isolation Levels, SELECT FOR UPDATE & SKIP LOCKED",
			"steps": [
				{
					"tag": "Bản chất",
					"heading": "Read Committed (mặc định) vs Repeatable Read vs Serializable",
					"body": "Read Committed thấy dữ liệu đã commit mới nhất ở mỗi câu lệnh (dễ dính Lost Update nếu đọc-rồi-cộng ở app). Giải pháp: dùng UPDATE atomic (SET qty = qty - 1 WHERE qty > 0) hoặc SELECT ... FOR UPDATE.",
					"code": "SELECT id FROM jobs WHERE status='NEW' ORDER BY id LIMIT 10 FOR UPDATE SKIP LOCKED;",
					"takeaway": "SKIP LOCKED biến Postgres thành job queue an toàn không đụng lock giữa các worker.",
				},
				{
					"tag": "Bẫy",
					"heading": "Tránh Deadlock như thế nào?",
					"body": "Deadlock xảy ra khi Tx1 khoá A chờ B, Tx2 khoá B chờ A. Cách phòng: mọi transaction phải khoá tài nguyên theo CÙNG MỘT THỨ TỰ (vd: sort id tăng dần trước khi UPDATE).",
					"takeaway": "Khoá theo thứ tự ID cố định + giữ transaction ngắn nhất có thể.",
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
			"level": "mid",
			"title": "TEXT vs VARCHAR, ENUM Trap & Range Types (Chống trùng lịch)",
			"steps": [
				{
					"tag": "Bẫy",
					"heading": "TEXT vs VARCHAR(n) vs CHAR(n) & Bẫy ENUM",
					"body": "Trong Postgres, `TEXT`, `VARCHAR` và `VARCHAR(n)` dùng CHUNG cấu trúc lưu trữ bên dưới -> **hiệu năng đọc/ghi bằng nhau 100%** (chỉ khác rule kiểm tra độ dài). Tránh `CHAR(n)` vì độn khoảng trắng thừa. Cẩn thận `ENUM`: thêm giá trị được nhưng **không thể xoá/đổi vị trí** dễ dàng -> dùng Lookup Table hoặc CHECK constraint linh hoạt hơn.",
					"fact": "Nếu đổi `VARCHAR(50)` lên `VARCHAR(200)` trong Postgres, chỉ tốn ~1ms sửa metadata (không viết lại bảng!). Còn đổi từ `TEXT` hay `INT` sang `BIGINT` mới lock toàn bảng.",
					"takeaway": "Ưu tiên `TEXT` + `CHECK (length(col) <= 200)` và Lookup Table thay cho `ENUM` nếu giá trị hay thay đổi.",
				},
				{
					"tag": "Thực tế",
					"heading": "Range Types (tsrange/daterange) + EXCLUDE USING gist",
					"body": "Bài toán đặt phòng / đặt lịch: làm sao cấm 2 người đặt trùng khoảng thời gian của cùng 1 phòng dù gọi song song? Chỉ cần 1 constraint `EXCLUDE USING gist` với `tsrange` — Postgres khoá trùng ngay ở tầng Index, không cần code app check tay!",
					"code": "CREATE EXTENSION btree_gist;\nALTER TABLE bookings ADD CONSTRAINT no_overlap\n  EXCLUDE USING gist (room_id WITH =, during WITH &&);",
					"fact": "Toán tử `&&` kiểm tra hai khoảng thời gian có giao nhau (overlap) hay không — an toàn 100% trước Race Condition!",
					"takeaway": "Dùng tsrange/daterange + EXCLUDE USING gist để chống double-booking ngay ở DB.",
				},
			],
		},
		{
			"id": "pg_search_cte",
			"level": "mid",
			"title": "Full-Text Search (tsvector), pg_trgm (ILIKE) & Recursive CTE",
			"steps": [
				{
					"tag": "Thực tế",
					"heading": "Tìm kiếm nhanh không cần Elasticsearch: tsvector & pg_trgm",
					"body": "Khi cần tìm kiếm văn bản có stemming (`running` -> `run`) và xếp hạng `ts_rank`, dùng `tsvector` + `tsquery` + GIN Index. Khi cần tìm kiếm mờ hoặc `ILIKE '%abc%'` (như tìm tên sản phẩm/email có wildcard ở đầu), bật extension `pg_trgm` + `GIN (col gin_trgm_ops)` để `ILIKE '%abc%'` chạy nhanh tính bằng ms!",
					"code": "CREATE EXTENSION pg_trgm;\nCREATE INDEX idx_prod_name_trgm ON products USING gin (name gin_trgm_ops);\nSELECT * FROM products WHERE name ILIKE '%coffee%';",
					"fact": "Bình thường `ILIKE '%coffee%'` luôn chạy Seq Scan dù có B-Tree! Chỉ `pg_trgm` + GIN mới index được wildcard ở đầu (`%...`).",
					"takeaway": "Dùng tsvector+GIN cho Full-Text Search; dùng pg_trgm+GIN cho ILIKE '%...%' và fuzzy search.",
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
		{"id": "pgs10", "title": "EXCLUDE USING gist", "core": "Ràng buộc chống chồng lấn khoảng thời gian (tsrange) ngay ở tầng DB Index.", "analogy": "Sổ đặt phòng tự khoá nét bút nếu giờ mới đè lên giờ đã có người đặt.", "one_liner": "Dùng tsrange + EXCLUDE USING gist chống double-booking không lo Race Condition."},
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
}
