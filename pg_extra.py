"""Nội dung bổ sung (pg): bài học, câu hỏi, case, lab thêm vào SPEC. Schema: ../pocket-techkit/CONTENT_SCHEMA.md."""

LESSONS = [
	{
		"id": "pg_vac_tuning",
		"level": "mid",
		"title": "Autovacuum: công thức kích hoạt, cost delay & tune theo bảng",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "Autovacuum chạy khi nào? threshold + scale_factor x số dòng",
				"body": (
					"1) Với mỗi bảng, autovacuum so n_dead_tup với: autovacuum_vacuum_threshold (mặc định 50) + autovacuum_vacuum_scale_factor (mặc định 0.2) x số dòng của bảng.\n"
					"2) Bảng 50 triệu dòng: 50 + 0.2 x 50.000.000 = hơn 10 triệu dead tuple mới được dọn. Bảng càng lớn thì càng dọn muộn, bloat càng nặng.\n"
					"3) Bảng chỉ INSERT (append-only) có ngưỡng riêng autovacuum_vacuum_insert_threshold + autovacuum_vacuum_insert_scale_factor (PG13+), để đánh dấu all-visible và freeze sớm.\n"
					"4) Launcher thức mỗi autovacuum_naptime (mặc định 1 phút), tối đa autovacuum_max_workers (mặc định 3) worker chạy cùng lúc."
				),
				"diagram": (
					"dead_tuples > 50 + 0.2 x reltuples ?\n"
					"  bảng 10.000 dòng     -> ~2.050   (dọn sớm)\n"
					"  bảng 50.000.000 dòng -> ~10.000.050 (dọn muộn!)\n"
					"        │ có\n"
					"        ▼\n"
					"  launcher gọi worker (mỗi naptime, <= max_workers)"
				),
				"code": "SELECT relname, n_live_tup, n_dead_tup,\n       round(50 + 0.2 * n_live_tup) AS trigger_at\nFROM pg_stat_user_tables\nORDER BY n_dead_tup DESC LIMIT 10;\n\nALTER TABLE events SET (autovacuum_vacuum_scale_factor = 0.01);",
				"takeaway": "Scale_factor mặc định 0.2 quá lớn cho bảng khổng lồ; hạ riêng từng bảng nóng bằng storage parameter.",
			},
			{
				"tag": "Thực chiến",
				"heading": "Cost-based delay: vì sao tăng max_workers không làm vacuum nhanh hơn",
				"body": (
					"1) Autovacuum bị làm chậm có chủ đích: mỗi page đọc/ghi/làm bẩn tính một khoản cost; chạm cost_limit thì worker ngủ cost_delay ms. Mặc định autovacuum_vacuum_cost_delay = 2ms.\n"
					"2) autovacuum_vacuum_cost_limit = -1 nghĩa là dùng vacuum_cost_limit chung, và theo tài liệu giá trị này được CHIA theo tỷ lệ cho các worker đang chạy. Thêm worker chỉ chia nhỏ ngân sách, tổng tốc độ dọn gần như không đổi.\n"
					"3) Muốn bảng nóng được dọn nhanh: nâng cost_limit (hoặc giảm cost_delay) RIÊNG cho bảng đó rồi đo I/O, thay vì nâng toàn cụm.\n"
					"4) Bật log_autovacuum_min_duration để xem mỗi lần vacuum mất bao lâu, dọn được bao nhiêu."
				),
				"code": "ALTER TABLE ledger SET (\n  autovacuum_vacuum_cost_limit = 2000,\n  autovacuum_vacuum_scale_factor = 0.02\n);\n-- log: ghi lại mọi lần autovacuum quá 1 giây\nALTER SYSTEM SET log_autovacuum_min_duration = '1s';",
				"takeaway": "Throughput vacuum bị chặn bởi cost budget dùng chung; tune cost_limit theo bảng, không phải thêm worker.",
			},
			{
				"tag": "Bẫy",
				"heading": "Vacuum đang chạy không có nghĩa là đang dọn được",
				"body": (
					"1) Dead tuple còn được snapshot cũ nhìn thấy (transaction treo, replication slot, prepared transaction) thì vacuum chạy xong vẫn không xoá được: đây là lỗi xmin horizon.\n"
					"2) Vacuum thường bị huỷ khi xung đột lock với lệnh DDL (autovacuum tự huỷ nhường lock), riêng loại chống wraparound thì không nhường.\n"
					"3) Hạ scale_factor GLOBAL xuống rất thấp làm autovacuum liên tục lao vào mọi bảng nhỏ, tốn worker. Nên tune theo bảng nóng."
				),
				"takeaway": "Chẩn đoán đủ 3 tầng: ngưỡng kích hoạt, tốc độ (cost), và khả năng dọn (xmin horizon).",
			},
		],
	},
	{
		"id": "pg_freeze_wrap",
		"level": "adv",
		"title": "XID, Freeze & Wraparound: vì sao Postgres ép bạn phải vacuum",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "XID 32-bit, tuple frozen và relfrozenxid/datfrozenxid",
				"body": (
					"1) Mỗi transaction ghi dùng 1 xid 32-bit. Xid so sánh theo vòng tròn nên tuple chỉ phân biệt được quá khứ/tương lai trong khoảng ~2 tỷ xid; tài liệu yêu cầu vacuum mọi bảng ít nhất một lần mỗi 2 tỷ transaction.\n"
					"2) Freeze: VACUUM đánh dấu tuple đủ cũ là frozen, nghĩa là nhìn thấy được với mọi snapshot, không còn phụ thuộc xid.\n"
					"3) pg_class.relfrozenxid là mốc 'mọi xid trước nó đã freeze' của từng bảng; pg_database.datfrozenxid là min của các bảng trong database. age() cho biết đã trôi bao nhiêu transaction kể từ mốc đó."
				),
				"diagram": (
					"vòng xid (2^32)\n"
					"      ┌───────────────┐\n"
					"      │ quá khứ ~2 tỷ │ <- nhìn thấy\n"
					"  xid hiện tại        │\n"
					"      │ tương lai ~2 tỷ│ <- chưa tồn tại\n"
					"      └───────────────┘\n"
					"tuple quá cũ không freeze -> 'trở thành tương lai'"
				),
				"code": "SELECT datname, age(datfrozenxid) FROM pg_database ORDER BY 2 DESC;\n\nSELECT c.oid::regclass AS tbl,\n       greatest(age(c.relfrozenxid), age(t.relfrozenxid)) AS age\nFROM pg_class c\nLEFT JOIN pg_class t ON c.reltoastrelid = t.oid\nWHERE c.relkind IN ('r', 'm')\nORDER BY 2 DESC LIMIT 10;",
				"takeaway": "Wraparound là bài toán đếm tuổi xid: theo dõi age(relfrozenxid) từng bảng và age(datfrozenxid) từng database.",
			},
			{
				"tag": "Thực chiến",
				"heading": "Các ngưỡng freeze: min_age, table_age, max_age, failsafe",
				"body": (
					"1) vacuum_freeze_min_age (mặc định 50 triệu): lúc vacuum chạy, tuple già hơn mức này mới bị freeze.\n"
					"2) vacuum_freeze_table_age: khi tuổi relfrozenxid vượt ngưỡng này, VACUUM chuyển sang kiểu aggressive, quét cả các page all-visible nhưng chưa all-frozen.\n"
					"3) autovacuum_freeze_max_age (mặc định 200 triệu): tuổi relfrozenxid chạm mức này thì autovacuum 'to prevent wraparound' CHẠY DÙ bạn đã tắt autovacuum. Chỉnh được lúc khởi động, hạ riêng được từng bảng.\n"
					"4) vacuum_failsafe_age (mặc định 1,6 tỷ, PG14+): vacuum bỏ cost delay và bỏ qua index vacuuming để chạy đua cứu cụm.\n"
					"5) Còn dưới 3 triệu xid, Postgres từ chối lệnh cần xid mới cho tới khi có database-wide VACUUM."
				),
				"fact": "Autovacuum chống wraparound không thể tắt bằng autovacuum = off. Muốn đỡ đau thì chủ động VACUUM FREEZE vào giờ thấp điểm, đừng đợi nó tự nổ giữa giờ cao điểm.",
				"takeaway": "200 triệu là ngưỡng ép buộc; 1,6 tỷ là chế độ khẩn cấp; dưới 3 triệu là ngừng nhận ghi.",
			},
			{
				"tag": "Bẫy",
				"heading": "Vacuum freeze xong mà age vẫn không giảm",
				"body": (
					"1) Freeze chỉ xử lý được tuple cũ hơn xmin horizon. Replication slot, prepared transaction hoặc transaction treo giữ horizon thì age(datfrozenxid) không nhúc nhích.\n"
					"2) Bảng lớn bất biến (log cũ) mà không partition thì lần nào aggressive vacuum cũng quét lại nhiều. Partition theo thời gian, freeze partition cũ một lần, để các lần sau bỏ qua page đã all-frozen.\n"
					"3) Cảnh báo sớm theo dõi age(datfrozenxid) tăng theo thời gian, đặt alert ở mức thấp hơn nhiều so với autovacuum_freeze_max_age để còn thời gian xử lý."
				),
				"takeaway": "Khi age không giảm: tìm thứ ghim horizon trước, rồi mới tính chuyện tăng tốc vacuum.",
			},
		],
	},
	{
		"id": "pg_hot_bloat_diag",
		"level": "mid",
		"title": "HOT update, đo bloat thật & cách thu hồi (VACUUM FULL vs pg_repack)",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "HOT update: hai điều kiện và cách đọc n_tup_hot_upd",
				"body": (
					"1) HOT (Heap-Only Tuple) cần: (a) UPDATE không đổi cột nào nằm trong index, và (b) còn chỗ trống trong CÙNG page để chứa phiên bản mới.\n"
					"2) Đạt cả hai thì không phải thêm entry vào mọi index; bản cũ nối với bản mới bằng chuỗi trong page và được dọn gọn khi page được đọc/ghi.\n"
					"3) Đọc pg_stat_user_tables: n_tup_hot_upd / n_tup_upd là tỷ lệ HOT. Cột n_tup_newpage_upd (có trong docs hiện hành) đếm update phải nhảy sang page mới: số này cao nghĩa là page đầy, hãy hạ fillfactor.\n"
					"4) HOT thấp mà newpage_upd cũng thấp: bạn đang sửa cột có index (ví dụ index cột updated_at)."
				),
				"code": "SELECT relname, n_tup_upd, n_tup_hot_upd, n_tup_newpage_upd,\n       round(100.0 * n_tup_hot_upd / nullif(n_tup_upd, 0), 1) AS hot_pct\nFROM pg_stat_user_tables\nORDER BY n_tup_upd DESC LIMIT 10;\n\nALTER TABLE sessions SET (fillfactor = 85);",
				"takeaway": "HOT ít thì hoặc thiếu chỗ trong page (fillfactor), hoặc đang sửa cột có index (bỏ index thừa).",
			},
			{
				"tag": "Thực chiến",
				"heading": "n_dead_tup chỉ là ước lượng; pgstattuple mới là số đo thật",
				"body": (
					"1) n_dead_tup trong pg_stat_user_tables là ước lượng từ bộ đếm thống kê, và về 0 ngay sau vacuum dù file bảng vẫn to.\n"
					"2) pgstattuple (extension) quét thật: dead_tuple_percent cho biết rác chưa dọn, free_percent cho biết chỗ trống đã dọn nhưng chưa trả OS. Bảng bloat sau vacuum: dead thấp, free cao.\n"
					"3) pgstattuple đọc toàn bảng nên tốn I/O; pgstattuple_approx dùng visibility map nên rẻ hơn (dead tuple chính xác, live và free chỉ xấp xỉ).\n"
					"4) Quyền: mặc định chỉ role pg_stat_scan_tables được gọi."
				),
				"code": "CREATE EXTENSION IF NOT EXISTS pgstattuple;\nSELECT table_len, dead_tuple_percent, free_percent\nFROM pgstattuple_approx('orders'::regclass);",
				"takeaway": "Đo bloat bằng pgstattuple_approx (rẻ) trước, chỉ dùng pgstattuple (đắt) khi cần số chính xác.",
			},
			{
				"tag": "Why-Not",
				"heading": "Thu hồi đĩa: VACUUM thường, VACUUM FULL hay pg_repack?",
				"body": (
					"1) VACUUM thường chỉ đánh dấu chỗ trống để tái sử dụng; chỉ trả OS khi các page CUỐI file trống hoàn toàn.\n"
					"2) VACUUM FULL viết lại cả bảng và index, giữ ACCESS EXCLUSIVE suốt thời gian chạy, cần thêm dung lượng xấp xỉ kích thước bảng.\n"
					"3) pg_repack (extension ngoài) dựng bản sao song song, bắt thay đổi bằng trigger rồi hoán đổi với khoá ngắn; cần khoá chính hoặc unique index NOT NULL và cũng cần chỗ trống cỡ bảng.\n"
					"4) Index phình riêng thì REINDEX CONCURRENTLY (PG12+) là đủ."
				),
				"takeaway": "Bảng nóng 24/7: pg_repack hoặc partition + DROP; VACUUM FULL chỉ khi có cửa sổ bảo trì.",
			},
		],
	},
	{
		"id": "pg_repl_stream_logical",
		"level": "adv",
		"title": "Streaming vs Logical Replication: chọn đúng công cụ",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "Physical (streaming) sao chép WAL nguyên cụm; Logical sao chép thay đổi theo dòng",
				"body": (
					"1) Streaming (physical): replica nhận và replay WAL, là bản sao từng byte của CẢ cụm, cùng major version, ở chế độ hot standby chỉ đọc. Dùng cho HA, failover và scale đọc.\n"
					"2) Logical: WAL được giải mã thành INSERT/UPDATE/DELETE theo publication; subscriber là một database độc lập, ghi được, có thể khác major version, chỉ lấy bảng cần.\n"
					"3) Mỗi bảng publish UPDATE/DELETE cần replica identity: mặc định là khoá chính; không có khoá thì phải REPLICA IDENTITY FULL (cả dòng làm khoá, đắt).\n"
					"4) Cả hai đều dùng replication slot ở publisher để giữ WAL cho tới khi bên nhận xác nhận."
				),
				"diagram": (
					"Physical:  [Primary] ──WAL byte──▶ [Standby]  (read-only,\n"
					"                                    cùng version, cả cụm)\n"
					"Logical:   [Publisher] ─row change─▶ [Subscriber]\n"
					"           (bảng chọn lọc)         (ghi được, version khác)"
				),
				"code": "-- Publisher\nCREATE PUBLICATION pub_orders FOR TABLE orders, order_items;\n-- Subscriber\nCREATE SUBSCRIPTION sub_orders\n  CONNECTION 'host=<PUB_HOST> dbname=shop user=repl'\n  PUBLICATION pub_orders;",
				"takeaway": "HA và scale đọc: physical. Nâng cấp version, tách bảng, đẩy CDC: logical.",
			},
			{
				"tag": "Bẫy",
				"heading": "Những thứ logical replication KHÔNG làm giúp bạn",
				"body": (
					"1) DDL không được replicate. Đổi schema phải tự áp hai phía; với thay đổi chỉ-thêm, nên áp cho subscriber trước để dòng mới không lỗi.\n"
					"2) Sequence: dữ liệu cột serial/identity được replicate như dữ liệu bảng, nhưng bản thân sequence không tiến theo. Chuyển sang subscriber (switchover/failover) mà quên đồng bộ sequence thì ghi mới sẽ trùng khoá.\n"
					"3) Large objects không được replicate.\n"
					"4) Dữ liệu vi phạm ràng buộc ở subscriber (ví dụ trùng khoá) làm apply worker dừng cho tới khi bạn xử lý, trong lúc đó slot không tiến và publisher giữ WAL ngày càng nhiều."
				),
				"fact": "Có thể bỏ qua 1 transaction lỗi bằng ALTER SUBSCRIPTION ... SKIP (lsn = ...) nhưng tài liệu cảnh báo: bỏ cả transaction có thể làm subscriber lệch dữ liệu.",
				"takeaway": "Trước cutover logical: kiểm DDL đã khớp, sequence đã nhích, không còn bảng thiếu replica identity.",
			},
			{
				"tag": "Nâng cao",
				"heading": "Logical slot và failover của primary (PG17+)",
				"body": (
					"1) Slot logical nằm trên primary và mặc định không có mặt trên standby; sau failover subscriber không còn slot để tiếp tục từ đúng vị trí.\n"
					"2) PG17+ cho phép đánh dấu slot failover = true và để standby đồng bộ slot (sync_replication_slots = on trên standby), kèm primary_slot_name, hot_standby_feedback = on và dbname trong primary_conninfo.\n"
					"3) Nên liệt kê slot vật lý của standby trong synchronized_standby_slots trên primary để subscriber không đọc vượt xa standby.\n"
					"4) Phiên bản cũ hơn: Debezium/consumer phải tự dựng lại slot và có thể mất hoặc đọc lại một đoạn thay đổi."
				),
				"takeaway": "Muốn CDC sống sót qua failover, dùng failover slot (PG17+) hoặc chấp nhận re-snapshot có kiểm soát.",
			},
		],
	},
	{
		"id": "pg_sync_failover",
		"level": "adv",
		"title": "synchronous_commit, synchronous_standby_names & Failover an toàn",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "Năm mức synchronous_commit: chờ ai, chờ tới đâu",
				"body": (
					"1) local: chờ flush WAL ở primary, không chờ standby.\n"
					"2) remote_write: standby đã ghi WAL vào file hệ thống (sống sót nếu tiến trình Postgres của standby chết, chưa chắc nếu OS chết).\n"
					"3) on: standby đã flush WAL xuống đĩa bền vững (mặc định khi có sync standby).\n"
					"4) remote_apply: standby đã replay, dữ liệu đã đọc được trên standby. Latency lớn nhất.\n"
					"5) off: không chờ cả flush local; mất tối đa một đoạn commit gần nhất nếu crash, nhưng không làm hỏng DB.\n"
					"Các cột write_lag, flush_lag, replay_lag trong pg_stat_replication đo đúng độ trễ mà từng mức sẽ gây ra cho commit."
				),
				"diagram": (
					"commit ──▶ flush local ──▶ [remote_write] ──▶ [on]\n"
					"                          standby ghi       standby flush\n"
					"                                               │\n"
					"                                               ▼\n"
					"                                         [remote_apply]\n"
					"                                         standby replay"
				),
				"takeaway": "Mức càng cao thì RPO càng tốt và latency ghi càng lớn; chọn theo từng loại giao dịch bằng SET LOCAL.",
			},
			{
				"tag": "Thực chiến",
				"heading": "synchronous_standby_names: FIRST (ưu tiên) vs ANY (quorum)",
				"body": (
					"1) 'FIRST 1 (s1, s2)': chờ standby ưu tiên cao nhất còn sống; s1 chết thì s2 lên thay.\n"
					"2) 'ANY 1 (s1, s2)': chờ bất kỳ 1 trong 2 trả lời (quorum), thường commit theo standby nhanh hơn.\n"
					"3) Chỉ khai MỘT standby đồng bộ ('s1'): theo tài liệu commit có thể không bao giờ hoàn tất nếu standby đó chết, toàn bộ ghi treo. Đây là lỗi thiết kế HA kinh điển.\n"
					"4) Muốn chịu được mất 1 node: ít nhất 2 standby với ANY 1 hoặc FIRST 1, hoặc 3 node với ANY 2."
				),
				"code": "ALTER SYSTEM SET synchronous_standby_names = 'ANY 1 (s1, s2)';\nSELECT pg_reload_conf();\n\nSELECT application_name, sync_state, replay_lag\nFROM pg_stat_replication;",
				"takeaway": "Sync replication đổi availability của ghi lấy RPO = 0; luôn dư ít nhất một standby ứng viên.",
			},
			{
				"tag": "Bẫy",
				"heading": "Failover: promote, split brain và pg_rewind",
				"body": (
					"1) Promote standby bằng pg_promote() hoặc công cụ HA (Patroni). Thời gian chờ promote gồm cả phần WAL đã nhận nhưng chưa replay: replay_lag cao nghĩa là RTO dài.\n"
					"2) Synchronous replication KHÔNG chống split brain. Primary cũ quay lại vẫn có thể nhận ghi nếu client còn trỏ vào nó. Cần fencing (hạ cấp, tắt, STONITH) và leader lease qua etcd/Consul.\n"
					"3) Đưa primary cũ về làm standby bằng pg_rewind (yêu cầu data checksums hoặc wal_log_hints đã bật từ trước) hoặc dựng lại từ base backup.\n"
					"4) Sau failover phải kiểm lại sync standby names, slot, và cập nhật endpoint của PgBouncer."
				),
				"takeaway": "Failover tốt = leader lease + fencing + pg_rewind; sync replication chỉ đảm bảo dữ liệu, không đảm bảo ai là primary.",
			},
		],
	},
	{
		"id": "pg_replica_read_conflict",
		"level": "adv",
		"title": "Đọc từ replica: read-your-writes, recovery conflict & slot giữ WAL",
		"steps": [
			{
				"tag": "Thực chiến",
				"heading": "Bốn cách giữ read-your-writes khi có replica",
				"body": (
					"1) Route request ngay sau mutation về primary trong N giây (đơn giản, đủ cho đa số).\n"
					"2) LSN token: sau commit lấy pg_current_wal_lsn() gắn vào session; request đọc sau đó chỉ chạy trên replica có pg_last_wal_replay_lsn() >= token, không thì quay về primary.\n"
					"3) remote_apply cho riêng đường ghi quan trọng (SET LOCAL): replica đã replay mới trả commit, đổi lại latency và rủi ro treo khi mất standby.\n"
					"4) Sticky session theo user trong vài giây.\n"
					"Mặc định async nên replay_lag xấp xỉ độ trễ để dữ liệu mới nhìn thấy được trên replica."
				),
				"code": "-- primary, ngay sau COMMIT\nSELECT pg_current_wal_lsn();\n-- replica, trước khi đọc\nSELECT pg_last_wal_replay_lsn() >= '0/5000000'::pg_lsn AS caught_up;",
				"takeaway": "Chọn cách rẻ nhất thoả yêu cầu nhất quán; LSN token chính xác hơn nhưng phải viết middleware.",
			},
			{
				"tag": "Bẫy",
				"heading": "Recovery conflict: ba nút xoay và cái giá của từng nút",
				"body": (
					"1) Replay WAL cần xoá dòng mà query trên standby còn cần: replay chờ tối đa max_standby_streaming_delay (mặc định 30 giây) rồi huỷ query. Con số này là tổng thời gian cho phép replay bị trễ, không phải thời gian tối đa của một query.\n"
					"2) Nâng delay (-1 là chờ vô hạn) thì query sống, nhưng replica lag tăng và read-your-writes tệ đi.\n"
					"3) hot_standby_feedback = on (mặc định off): standby báo xmin lên primary để vacuum giữ lại dòng. Hết huỷ query, đổi lại bloat ở primary.\n"
					"4) Tách replica riêng cho báo cáo: không ảnh hưởng replica phục vụ app.\n"
					"Theo dõi bằng pg_stat_database_conflicts trên standby."
				),
				"takeaway": "Conflict là đánh đổi ba chiều: query dài sống, replica lag, hay primary bloat. Chọn một và đo.",
			},
			{
				"tag": "Nâng cao",
				"heading": "Replication slot vật lý giữ WAL: wal_status và max_slot_wal_keep_size",
				"body": (
					"1) Slot (primary_slot_name trên standby) đảm bảo primary không xoá WAL standby còn cần. Standby tắt lâu thì WAL tồn đọng ở primary.\n"
					"2) max_slot_wal_keep_size mặc định -1 là giữ không giới hạn cho tới khi đầy đĩa. Đặt giá trị dương thì slot nào tụt quá mức sẽ bị bỏ rơi.\n"
					"3) pg_replication_slots.wal_status: reserved (trong max_wal_size), extended (vượt max_wal_size nhưng còn giữ), unreserved (sắp mất WAL), lost (slot không dùng được, standby phải dựng lại). safe_wal_size cho biết còn bao nhiêu byte WAL trước khi slot thành lost.\n"
					"4) Alert ở wal_status khác reserved và khi safe_wal_size nhỏ."
				),
				"code": "SELECT slot_name, active, wal_status, safe_wal_size\nFROM pg_replication_slots\nORDER BY safe_wal_size NULLS FIRST;\n\nALTER SYSTEM SET max_slot_wal_keep_size = '50GB';",
				"takeaway": "Chọn giữa hai rủi ro: không giới hạn (đĩa primary đầy) hay có giới hạn (standby có thể phải dựng lại).",
			},
		],
	},
	{
		"id": "pg_pooler_partition",
		"level": "adv",
		"title": "PgBouncer pool modes & Partitioning cơ bản",
		"steps": [
			{
				"tag": "Bản chất",
				"heading": "Ba pool mode: session, transaction, statement",
				"body": (
					"1) session: client giữ một server connection suốt phiên. Tương thích đầy đủ nhưng gom ít nhất.\n"
					"2) transaction: server connection chỉ gắn với client trong một transaction rồi trả về pool. Phổ biến nhất cho web, nhưng mọi tính năng gắn với phiên không còn đáng tin: SET không LOCAL, advisory lock cấp session, LISTEN, temp table, SQL-level PREPARE.\n"
					"3) statement: mỗi câu lệnh một lượt, không cho transaction nhiều câu. Hiếm dùng.\n"
					"4) Prepared statement giao thức (protocol-level) chạy được ở transaction/statement mode khi max_prepared_statements khác 0; SQL-level PREPARE/EXECUTE thì không được theo dõi."
				),
				"diagram": (
					"500 client ─▶ [PgBouncer pool_mode=transaction]\n"
					"                 default_pool_size = 20 / (user, db)\n"
					"                          │ 20 server connections\n"
					"                          ▼\n"
					"                     [Postgres backends]"
				),
				"code": "SHOW POOLS;\n-- cl_waiting > 0 và maxwait tăng: pool quá nhỏ hoặc DB quá chậm\n-- pgbouncer.ini\n-- pool_mode = transaction\n-- default_pool_size = 20\n-- max_prepared_statements = 100",
				"takeaway": "Dùng transaction mode, SET LOCAL thay SET, tránh advisory lock session; đọc SHOW POOLS để biết có hàng chờ không.",
			},
			{
				"tag": "Thực chiến",
				"heading": "Partitioning cơ bản: pruning, khoá chính và ATTACH không khoá lâu",
				"body": (
					"1) RANGE (thời gian), LIST (tenant/vùng), HASH (chia đều) là ba kiểu declarative partition.\n"
					"2) Khoá chính/unique phải chứa tất cả cột partition key (không thể ép unique xuyên partition).\n"
					"3) Lợi ích thật: partition pruning (query có điều kiện trên partition key chỉ quét vài partition) và DROP/DETACH partition cũ thay DELETE hàng loạt.\n"
					"4) ATTACH PARTITION quét bảng để kiểm tra ràng buộc dưới ACCESS EXCLUSIVE trên partition đó; thêm trước CHECK khớp ràng buộc thì khỏi quét, attach xong thì bỏ CHECK.\n"
					"5) Quá nhiều partition làm planner và bộ nhớ mỗi session tốn thêm; tài liệu nói vài nghìn vẫn ổn nếu query prune còn rất ít."
				),
				"code": "CREATE TABLE events (\n  id bigint, created_at timestamptz NOT NULL, payload jsonb,\n  PRIMARY KEY (id, created_at)\n) PARTITION BY RANGE (created_at);\n\nALTER TABLE events_2026_12 ADD CONSTRAINT c CHECK (\n  created_at >= '2026-12-01' AND created_at < '2027-01-01');\nALTER TABLE events ATTACH PARTITION events_2026_12\n  FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');",
				"takeaway": "Partition vì pruning và vòng đời dữ liệu, không vì 'bảng to'. Query không có partition key thì quét tất cả partition.",
			},
		],
	},
]

SHORTS = [
	{"id": "pgs18", "title": "Công thức kích hoạt Autovacuum", "core": "Autovacuum chạy khi n_dead_tup > 50 + 0.2 x số dòng (threshold + scale_factor x reltuples). Bảng càng lớn càng dọn muộn.", "analogy": "Như quy định 'khi rác đầy 20% thể tích nhà mới gọi xe rác': căn hộ nhỏ gọi sớm, toà nhà 100 tầng chờ ngập tới tầng 20.", "one_liner": "Bảng nóng và lớn phải hạ autovacuum_vacuum_scale_factor riêng bằng ALTER TABLE ... SET (...), không đổi toàn cụm."},
	{"id": "pgs19", "title": "Freeze & Anti-wraparound Vacuum", "core": "Xid chỉ 32-bit nên VACUUM phải freeze tuple cũ. Tuổi relfrozenxid chạm autovacuum_freeze_max_age (200 triệu mặc định) thì autovacuum chống wraparound chạy kể cả khi đã tắt.", "analogy": "Như đóng dấu 'vĩnh viễn hợp lệ' lên giấy tờ cũ trước khi lịch quay vòng, kẻo giấy cũ bị hiểu nhầm là của tương lai.", "one_liner": "Theo dõi age(datfrozenxid) và chủ động VACUUM FREEZE giờ thấp điểm, đừng chờ vacuum khẩn cấp nổ giữa giờ cao điểm."},
	{"id": "pgs20", "title": "synchronous_standby_names: FIRST vs ANY", "core": "FIRST n chờ n standby ưu tiên cao nhất còn sống; ANY n chờ n standby bất kỳ trả lời (quorum). Chỉ khai một standby thì standby đó chết là ghi bị treo.", "analogy": "Cần 1 chữ ký: FIRST là chờ đúng giám đốc A, vắng thì tới giám đốc B; ANY là ai ký trước cũng được, nên nghỉ một người vẫn chạy.", "one_liner": "Muốn RPO = 0 mà vẫn chịu mất 1 node: ANY 1 (s1, s2) hoặc ANY 2 (s1, s2, s3)."},
	{"id": "pgs21", "title": "Slot giữ WAL: wal_status & max_slot_wal_keep_size", "core": "Slot khiến primary giữ WAL cho tới khi bên nhận xác nhận. max_slot_wal_keep_size mặc định -1 là không giới hạn; wal_status chuyển reserved -> extended -> unreserved -> lost.", "analogy": "Như thuê kho giữ hàng cho khách vắng mặt: không đặt hạn chót thì kho đầy, đặt hạn thì khách về trễ phải lấy hàng mới.", "one_liner": "Luôn đặt max_slot_wal_keep_size và alert khi wal_status khác reserved hoặc safe_wal_size sắp cạn."},
]

FACTS = [
	{"kind": "FACT", "title": "Lag trong pg_stat_replication có thể hiện NULL", "body": "Khi standby đã bắt kịp hoàn toàn và primary không có WAL mới, write_lag, flush_lag, replay_lag chỉ giữ giá trị đo gần nhất một lúc rồi về NULL (không phải 0). Đây là thiết kế có chủ đích của Postgres để đo độ trễ commit gần đây.", "tip": "Alert coi NULL là 'không có dữ liệu', đừng coi là 'lag 0'; kết hợp pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) để biết chắc còn tụt bao nhiêu byte."},
	{"kind": "TIP", "title": "scale_factor 0.2: bảng 100 triệu dòng chờ 20 triệu dead tuple", "body": "Ngưỡng autovacuum mặc định là 50 + 0.2 x số dòng. Ví dụ minh hoạ: bảng 100 triệu dòng phải tích khoảng 20 triệu dead tuple mới được dọn, trong khi bảng 10 nghìn dòng chỉ cần khoảng 2 nghìn. Bảng lớn bị bloat nặng hơn nhiều trước khi vacuum nhúc nhích.", "tip": "Với bảng nóng: ALTER TABLE t SET (autovacuum_vacuum_scale_factor = 0.01); rồi theo dõi last_autovacuum và n_dead_tup trong pg_stat_user_tables."},
]

QUIZZES = [
	{
		"id": "qz_pg_vac_threshold",
		"topic": "MVCC & Vacuum",
		"q": "Bảng orders 40 triệu dòng, autovacuum để mặc định. Khoảng bao nhiêu dead tuple thì autovacuum mới kích hoạt, và hướng xử lý hợp lý là gì?",
		"options": [
			"Khoảng 8 triệu (50 + 0,2 x 40 triệu); hạ scale_factor riêng bảng này xuống cỡ 0,01 để ngưỡng còn khoảng 400 nghìn",
			"Khoảng 2 triệu (5% số dòng); tăng autovacuum_max_workers lên 10 để mỗi lượt dọn xong nhanh hơn, trước khi dead tuple kịp tích tụ thêm nữa",
			"Khoảng 8 nghìn (0,02% số dòng); chỉ cần giữ autovacuum = on là đủ, ngưỡng đã tự co giãn theo kích thước bảng rồi",
			"Khoảng 40 triệu (bằng đúng số dòng của bảng); thay autovacuum bằng VACUUM FULL chạy theo lịch mỗi đêm cho gọn đĩa",
		],
		"answer": 0,
		"explain": "Ngưỡng = autovacuum_vacuum_threshold (50) + scale_factor (0,2) x số dòng, nên bảng 40 triệu dòng cần khoảng 8 triệu dead tuple. Hạ scale_factor theo bảng là cách chuẩn. Tăng max_workers không giúp vì cost limit được chia cho các worker; VACUUM FULL khoá ACCESS EXCLUSIVE.",
	},
	{
		"id": "qz_pg_wrap_forced",
		"topic": "MVCC & Vacuum",
		"q": "Bạn đặt autovacuum = off để đỡ tốn I/O. Bảng events có tuổi relfrozenxid chạm autovacuum_freeze_max_age. Điều gì xảy ra?",
		"options": [
			"Postgres vẫn tự chạy autovacuum chống wraparound cho bảng đó; muốn nhẹ hơn thì chủ động VACUUM FREEZE giờ thấp điểm",
			"Không có gì xảy ra vì autovacuum = off vô hiệu mọi vacuum tự động; tuổi xid cứ tăng cho tới khi bạn tự chạy VACUUM trong đợt bảo trì định kỳ",
			"Postgres tự đổi sang VACUUM FULL cho bảng đó để thu hồi xid nhanh nhất có thể và giữ ACCESS EXCLUSIVE cho tới khi hoàn tất",
			"Postgres tự đưa bộ đếm xid về 0 khi chạm ngưỡng, dữ liệu cũ vẫn đọc bình thường nên chỉ cần nâng autovacuum_freeze_max_age cao hơn",
		],
		"answer": 0,
		"explain": "Tài liệu nêu rõ hệ thống vẫn khởi chạy autovacuum để chống wraparound ngay cả khi autovacuum bị tắt. Bộ đếm xid không bao giờ reset; nếu không freeze, tuple cũ sẽ 'trở thành tương lai' và biến mất khỏi mọi snapshot.",
	},
	{
		"id": "qz_pg_sync_one",
		"topic": "Scale, Replication & HA",
		"q": "Cụm 1 primary và 2 standby s1, s2. Team đặt synchronous_standby_names = 's1' để RPO = 0. Đêm s1 reboot, mọi lệnh ghi treo. Cấu hình nào giữ RPO = 0 mà chịu được mất 1 standby?",
		"options": [
			"ANY 1 (s1, s2): commit chờ một trong hai standby xác nhận, nên mất 1 node vẫn tiếp tục ghi mà dữ liệu vẫn nằm trên ít nhất 1 standby",
			"FIRST 2 (s1, s2): chờ cả hai standby xác nhận cho an toàn tối đa, và khi một node chết thì Postgres tự hạ xuống chỉ chờ một node",
			"Giữ 's1' nhưng đổi synchronous_commit sang remote_apply, vì replay xong trên standby thì khởi động lại s1 không còn làm commit bị treo nữa",
			"Đặt synchronous_commit = local: commit chỉ chờ flush WAL ở primary nên không phụ thuộc standby mà vẫn đạt RPO = 0 nhờ streaming async",
		],
		"answer": 0,
		"explain": "Với danh sách chỉ một standby đồng bộ, commit có thể không bao giờ hoàn tất khi nó chết. ANY 1 trên hai standby là quorum: một trong hai trả lời là đủ. FIRST 2 còn tệ hơn (cần cả hai). remote_apply chỉ chờ lâu hơn; local không chờ standby nên không đảm bảo RPO = 0.",
	},
	{
		"id": "qz_pg_logical_ddl",
		"topic": "Scale, Replication & HA",
		"q": "Publisher vừa ALTER TABLE orders ADD COLUMN coupon text. Subscriber (logical replication) báo lỗi apply lặp đi lặp lại và WAL trên publisher phình. Nguyên nhân và cách xử lý đúng?",
		"options": [
			"DDL không được replicate tự động; thêm cột tương ứng ở subscriber cho apply chạy tiếp, lần sau áp thay đổi chỉ-thêm cho subscriber trước",
			"Cột mới làm replica identity bị hỏng; phải DROP SUBSCRIPTION rồi tạo lại và chạy lại toàn bộ initial sync cho mọi bảng đang nằm trong publication",
			"Publication mặc định replicate cả DDL nhưng lỗi do khác collation giữa hai cụm; cần đổi lc_collate của subscriber cho trùng với publisher",
			"Slot logical bị tràn bộ đệm gửi; tăng max_wal_senders trên publisher rồi restart cả hai cụm để cột mới tự được áp sang subscriber",
		],
		"answer": 0,
		"explain": "Logical replication không replicate schema/DDL. Dữ liệu có cột mới tới subscriber chưa có cột đó thì apply lỗi cho tới khi schema được cập nhật. Trong lúc lỗi, slot không tiến nên publisher giữ WAL. Các phương án khác không liên quan tới nguyên nhân thật.",
	},
	{
		"id": "qz_pg_adv_lock_pool",
		"topic": "Scale, Replication & HA",
		"q": "Cron worker dùng pg_advisory_lock(42) để chỉ một instance chạy, qua PgBouncer transaction mode. Thỉnh thoảng hai instance cùng chạy, có lúc lock không bao giờ nhả. Vì sao và sửa thế nào?",
		"options": [
			"Lock cấp session gắn với server connection, không gắn với client; dùng pg_advisory_xact_lock trong transaction hoặc cho worker này đi qua pool session",
			"PgBouncer cache kết quả hàm pg_advisory_lock giữa các client nên hai instance cùng thấy 'đã lấy'; tắt cache bằng cách đặt server_reset_query = DISCARD ALL",
			"Advisory lock chỉ hoạt động khi bảng có khoá chính; thêm PRIMARY KEY cho bảng cron_jobs rồi gọi lại pg_advisory_lock như cũ, không cần đổi gì khác",
			"Giá trị 42 trùng với một OID hệ thống nên lock bị Postgres nhả sớm; đổi sang số lớn hơn 2^31 thì lock sẽ bền qua nhiều transaction",
		],
		"answer": 0,
		"explain": "Ở transaction mode, giữa hai transaction server connection có thể được giao cho client khác. Lock session ở lại trên connection đó: client mới có thể thừa hưởng lock, client cũ thì mất lock. Advisory lock theo transaction (pg_advisory_xact_lock) hoặc session pool cho tác vụ này giải quyết triệt để.",
	},
]

TWISTS = [
	{
		"id": "tw_pg_wrap_peak",
		"topic": "MVCC & Vacuum",
		"scenario": "Mỗi tuần một autovacuum 'to prevent wraparound' trên bảng events 3TB chạy hàng chục giờ và làm I/O giờ cao điểm. Sếp đề nghị tắt autovacuum cho riêng bảng này. Bạn làm gì?",
		"options": [
			"Không tắt được loại chống wraparound; chủ động VACUUM FREEZE giờ thấp điểm, chỉnh cost_limit theo bảng, partition để phần cũ chỉ freeze một lần",
			"Đặt autovacuum_enabled = false cho bảng vì nó chỉ INSERT nên không sinh dead tuple, nghĩa là bảng này không bao giờ cần vacuum nữa, kể cả freeze",
			"Nâng autovacuum_freeze_max_age gần mức tối đa để vacuum chống wraparound hầu như không bao giờ kích hoạt, rồi chạy tay vào lúc nào rảnh",
			"Chuyển bảng events sang UNLOGGED để vacuum không phải ghi WAL, nhờ đó lần chạy tuần sau ngắn hơn rõ rệt và không còn tranh I/O",
		],
		"answer": 0,
		"why": "Autovacuum chống wraparound chạy bất chấp cấu hình tắt; tuple cũ phải được freeze dù bảng chỉ INSERT. Cách làm đúng là trả nợ freeze sớm vào giờ rảnh, bóp cost theo bảng, và partition để phần cũ đã all-frozen không bị quét lại. Nâng ngưỡng chỉ dồn nợ về một thời điểm nguy hiểm hơn.",
		"interview_say": "Anti-wraparound vacuum không tắt được; tôi lên lịch VACUUM FREEZE giờ thấp điểm, tune cost_limit theo bảng và partition theo thời gian để dữ liệu cũ chỉ freeze một lần.",
	},
	{
		"id": "tw_pg_logical_stuck",
		"topic": "Scale, Replication & HA",
		"scenario": "Sau khi tạo subscription để chuyển bảng sang cụm mới, pg_wal trên publisher tăng khoảng 5GB mỗi giờ; slot vẫn còn, log subscriber lặp lại 'duplicate key value violates unique constraint' ở một bảng.",
		"options": [
			"Apply dừng vì dữ liệu ở subscriber vi phạm ràng buộc nên slot không tiến, publisher giữ WAL; sửa dòng xung đột (hoặc SKIP có kiểm soát)",
			"Publisher thiếu checkpoint nên WAL không được tái chế; giảm checkpoint_timeout và chạy CHECKPOINT mỗi phút thì pg_wal sẽ tự co lại",
			"Phải DROP PUBLICATION rồi tạo lại để reset trạng thái; slot sẽ tự nhả toàn bộ WAL ngay khi publication mới xuất hiện trên publisher",
			"wal_level đang là replica nên thay đổi không phát đủ; chỉ cần ALTER SYSTEM SET wal_level = logical và reload là subscriber chạy tiếp",
		],
		"answer": 0,
		"why": "Theo tài liệu, dữ liệu đến vi phạm ràng buộc ở subscriber thì logical replication dừng tới khi được xử lý. Slot không xác nhận thì publisher giữ WAL. Bỏ qua transaction lỗi có thể làm subscriber lệch dữ liệu, nên cần xem DETAIL trong log trước. Đổi wal_level cần restart và không phải nguyên nhân ở đây.",
		"interview_say": "Slot đứng yên nên WAL tồn đọng; tôi xử lý xung đột ở subscriber, chỉ SKIP khi hiểu rõ transaction đó, và giám sát lag của slot để không đầy đĩa publisher.",
	},
	{
		"id": "tw_pg_pool_wait",
		"topic": "Scale, Replication & HA",
		"scenario": "SHOW POOLS của PgBouncer báo cl_waiting = 80 và maxwait tăng dần, trong khi CPU Postgres thấp và query trung bình 5ms. Team đề xuất tăng default_pool_size lên 500.",
		"options": [
			"Connection bị client giữ trong transaction mở (gọi API ngoài khi chưa COMMIT); rút ngắn transaction, đặt idle_in_transaction_session_timeout",
			"Postgres thiếu RAM cho shared_buffers nên mọi query phải chờ đĩa; tăng shared_buffers lên 80% RAM thì hàng chờ ở PgBouncer sẽ biến mất ngay",
			"PgBouncer là nút thắt đơn luồng vì pool_mode = transaction; chuyển sang session mode để mỗi client có connection riêng thì hết chờ",
			"max_connections của Postgres đang nhỏ hơn 100 nên mọi kết nối thứ 101 trở đi phải xếp hàng; tăng default_pool_size đúng bằng số client chờ",
		],
		"answer": 0,
		"why": "CPU thấp và query nhanh nhưng hàng chờ dài nghĩa là connection không rảnh: có client giữ chúng qua nhiều bước ngoài DB. Tăng pool lên 500 chỉ chuyển áp lực sang Postgres (process-per-connection). Session mode còn làm hàng chờ tệ hơn vì giữ connection suốt phiên.",
		"interview_say": "Tôi tìm client giữ transaction (idle in transaction trong pg_stat_activity), sửa ở ứng dụng và đặt timeout; chỉ khi query thật sự bận mới tính tới tăng pool.",
	},
]

WHYNOTS = [
	{
		"id": "wn_autovacuum_off",
		"topic": "MVCC & Vacuum",
		"tag": "Autovacuum",
		"q": "Tại sao không tắt autovacuum trên bảng ghi nhiều (đỡ tranh I/O) rồi tự VACUUM thủ công vào ban đêm?",
		"physics": "1) Dead tuple tích tụ suốt ngày giữa hai lần chạy tay: bảng bloat, index phình, Seq Scan đọc nhiều page rác.\n2) Autovacuum còn làm autoanalyze; tắt đi thì thống kê planner cũ dần và chọn plan sai khi dữ liệu thay đổi.\n3) Autovacuum chống wraparound vẫn chạy bất chấp cấu hình, và vì nợ freeze dồn lại nên khi nổ nó nặng hơn nhiều, trúng giờ cao điểm.",
		"senior": "Giữ autovacuum bật, tune theo bảng (scale_factor, cost_limit), và thêm VACUUM FREEZE chủ động giờ thấp điểm cho bảng khổng lồ. Alert theo age(relfrozenxid).",
		"exception": "Bảng staging bị TRUNCATE và nạp lại theo lô: có thể đặt autovacuum_enabled = false rồi ANALYZE thủ công ngay sau mỗi lần nạp.",
	},
	{
		"id": "wn_logical_for_ha",
		"topic": "Scale, Replication & HA",
		"tag": "Logical vs Streaming",
		"q": "Tại sao không dùng logical replication thay streaming replication làm bản dự phòng HA cho linh hoạt (chọn bảng, ghi được hai phía)?",
		"physics": "1) DDL không được replicate: mỗi lần đổi schema phải tự áp cho cả hai phía đúng thứ tự, sai là apply lỗi.\n2) Sequence không tiến theo; chuyển sang subscriber mà quên đồng bộ thì ghi mới trùng khoá. Large object cũng không được replicate.\n3) Mỗi bảng cần replica identity; dữ liệu vi phạm ràng buộc ở subscriber làm apply dừng. Subscriber không phải bản sao nguyên cụm nên failover cần nhiều bước thủ công.",
		"senior": "HA dùng streaming + Patroni (promote, fencing, pg_rewind). Logical dành cho nâng cấp major version, tách bảng sang cụm khác và đẩy CDC.",
		"exception": "Cutover nâng cấp version gần như không downtime, hoặc tách một tập bảng sang cụm riêng: logical là lựa chọn đúng, kèm checklist sequence và DDL.",
	},
	{
		"id": "wn_hot_standby_feedback",
		"topic": "Scale, Replication & HA",
		"tag": "Recovery conflict",
		"q": "Tại sao không bật hot_standby_feedback = on cho mọi replica để hết lỗi 'canceling statement due to conflict with recovery'?",
		"physics": "1) Standby báo xmin về primary nên vacuum ở primary không dọn được dòng mà query trên replica còn cần.\n2) Một báo cáo chạy hàng giờ trên replica khi đó hành xử như một transaction dài trên primary: dead tuple tích tụ, bảng và index phình.\n3) Bạn đổi lỗi huỷ query lấy bloat ở primary, tức là rủi ro chuyển từ replica (dễ sửa) sang primary (khó sửa).",
		"senior": "Tách replica riêng cho báo cáo, chỉ bật feedback ở đó cùng statement_timeout. Replica phục vụ app giữ feedback tắt và chấp nhận một ít conflict. Theo dõi pg_stat_database_conflicts.",
		"exception": "Workload gần như chỉ INSERT (ít UPDATE/DELETE) thì bloat từ feedback không đáng kể, bật được.",
	},
	{
		"id": "wn_pool_session_mode",
		"topic": "Scale, Replication & HA",
		"tag": "PgBouncer",
		"q": "Tại sao không để PgBouncer ở session mode cho mọi service cho khỏi phải sửa code?",
		"physics": "1) Session mode giữ một server connection cho tới khi client ngắt: 2.000 client dài hạn vẫn cần khoảng 2.000 backend process, tức là không giải quyết process-per-connection.\n2) Nó chỉ giúp khi client mở/đóng kết nối liên tục (đỡ chi phí handshake), không giúp gom kết nối.\n3) Hàng chờ ở pool lại càng dài vì mỗi client giữ connection cả lúc nó đang rảnh.",
		"senior": "Dùng transaction mode cho API web; đổi SET thành SET LOCAL, advisory lock theo transaction, bật max_prepared_statements. Session mode giữ cho tác vụ cần phiên thật.",
		"exception": "Dịch vụ dùng LISTEN/NOTIFY, advisory lock cấp session hoặc temp table: cho một pool session riêng với kích thước nhỏ.",
	},
]

INTERVIEWS = [
	{
		"id": "iv_pg_wraparound",
		"topic": "MVCC & Vacuum",
		"q": "Hệ thống giám sát báo age(datfrozenxid) của database production đã tới 1,3 tỷ và vẫn đang tăng. Bạn xử lý khẩn cấp và phòng ngừa lâu dài thế nào?",
		"rubric": [
			("Hiểu cơ chế freeze và wraparound", ["freeze", "relfrozenxid", "datfrozenxid", "wraparound", "xid 32-bit", "frozen"]),
			("Tìm thứ đang ghim horizon", ["pg_replication_slots", "pg_prepared_xacts", "backend_xmin", "xmin horizon", "idle in transaction", "age(relfrozenxid)"]),
			("Hành động khẩn cấp", ["vacuum freeze", "autovacuum_freeze_max_age", "vacuum_failsafe_age", "pg_terminate_backend", "cost_limit", "cost delay"]),
			("Phòng ngừa lâu dài", ["partition", "alert", "autovacuum_vacuum_scale_factor", "idle_in_transaction_session_timeout", "log_autovacuum_min_duration", "giám sát"]),
		],
		"model_answer": "Xid chỉ 32-bit nên VACUUM phải freeze tuple cũ; age(datfrozenxid) 1,3 tỷ nghĩa là ta đang tiến gần giới hạn wraparound, phía sau còn vài trăm triệu xid trước khi bị khống chế. Việc đầu tiên là tìm bảng có age(relfrozenxid) cao nhất và tìm thứ ghim xmin horizon: transaction idle in transaction, replication slot trong pg_replication_slots, prepared transaction trong pg_prepared_xacts. Kill hoặc xử lý chúng, nếu không freeze sẽ không tiến. Sau đó chạy VACUUM FREEZE trên các bảng tuổi cao nhất, nâng cost_limit tạm thời (vacuum_failsafe_age sẽ tự bỏ cost delay khi quá ngưỡng). Dài hạn: alert theo age sớm hơn rất nhiều so với autovacuum_freeze_max_age, tune scale_factor và cost theo bảng, đặt idle_in_transaction_session_timeout, partition bảng append-only để dữ liệu cũ chỉ freeze một lần.",
	},
	{
		"id": "iv_pg_sync_ha",
		"topic": "Scale, Replication & HA",
		"q": "Thiết kế Postgres cho hệ thống thanh toán: RPO = 0 và mất một node hoặc một AZ vẫn ghi được. Bạn cấu hình replication, failover và nêu các đánh đổi ra sao?",
		"rubric": [
			("Synchronous quorum", ["synchronous_standby_names", "any 1", "quorum", "synchronous_commit", "remote_write", "first 1"]),
			("Đánh đổi latency và availability", ["latency ghi", "rtt", "treo ghi", "một standby đồng bộ", "remote_apply", "rpo"]),
			("Failover và split brain", ["patroni", "fencing", "split brain", "etcd", "leader lease", "pg_rewind", "witness"]),
			("Đo lường và giám sát", ["pg_stat_replication", "replay_lag", "flush_lag", "sync_state", "max_slot_wal_keep_size", "wal_status"]),
		],
		"model_answer": "RPO = 0 cần synchronous replication, nhưng chỉ khai một standby đồng bộ thì mất nó là treo toàn bộ ghi, nên dùng ít nhất primary + 2 standby với synchronous_standby_names = 'ANY 1 (s1, s2)': commit chờ một trong hai xác nhận (remote_write hoặc on, tuỳ mức chịu rủi ro OS crash) và chịu được mất một node. Hai AZ không đủ cho cả RPO = 0 lẫn availability, cần tối thiểu ba failure domain, kể cả witness cho etcd. Failover dùng Patroni với leader lease; sync replication không chống split brain nên cần fencing primary cũ và dùng pg_rewind để đưa nó về làm standby. Đánh đổi: latency ghi tăng theo RTT giữa AZ; remote_apply chỉ dùng cho đường ghi cần đọc ngay. Giám sát pg_stat_replication (sync_state, write/flush/replay_lag) và wal_status của slot.",
	},
	{
		"id": "iv_pg_logical_upgrade",
		"topic": "Scale, Replication & HA",
		"q": "Nâng cấp major version cho database 2TB với downtime chỉ vài phút bằng logical replication. Bạn làm các bước nào, rủi ro ở đâu và rollback ra sao?",
		"rubric": [
			("Chuẩn bị và đồng bộ ban đầu", ["publication", "subscription", "initial sync", "pg_dump --schema-only", "replica identity", "wal_level"]),
			("Giám sát lag và slot", ["pg_stat_replication", "replay_lag", "pg_replication_slots", "restart_lsn", "wal_status", "max_slot_wal_keep_size"]),
			("Cutover", ["sequence", "setval", "ngừng ghi", "read-only", "pgbouncer", "cutover"]),
			("Rủi ro và rollback", ["ddl", "large object", "xung đột", "reverse replication", "pg_upgrade", "alter subscription"]),
		],
		"model_answer": "Dựng cụm mới ở version đích, restore schema bằng pg_dump --schema-only (DDL không được replicate), bảo đảm mọi bảng có khoá chính hoặc replica identity, wal_level = logical ở publisher. Tạo publication, rồi subscription để chạy initial sync và bắt kịp thay đổi. Trong lúc đó giám sát replay_lag, slot trong pg_replication_slots (restart_lsn, wal_status) vì slot đứng yên sẽ làm đầy WAL, và đóng băng DDL. Cutover: ngừng ghi (read-only hoặc PgBouncer pause), đợi lag về 0, nhích sequence bằng setval vì sequence không được replicate, rồi trỏ ứng dụng sang cụm mới. Rủi ro: large object không replicate, xung đột dữ liệu làm apply dừng, DDL quên áp. Rollback: dựng sẵn reverse replication về cụm cũ trước khi mở ghi, hoặc giữ cụm cũ read-only; phương án thay thế là pg_upgrade với downtime dài hơn.",
	},
]

DRILLS = [
	{
		"id": "drill_vac_read_stats",
		"topic": "MVCC & Vacuum",
		"title": "Đọc pg_stat_user_tables, pg_stat_activity & xid age",
		"summary": "Nhìn output của các view thống kê và tìm nguyên nhân bloat, vacuum không kịp hoặc tuổi xid không giảm.",
		"questions": [
			{
				"id": "pgdr_vac_1",
				"q": "autovacuum để mặc định. Bảng orders bị vacuum lần cuối cách 2 ngày dù update liên tục. Vì sao autovacuum chưa chạy lại?",
				"code": " relname | n_live_tup | n_dead_tup | last_autovacuum\n---------+------------+------------+------------------------\n orders  |   48000000 |    3100000 | 2026-12-10 03:12:09+07",
				"options": [
					"Ngưỡng là 50 + 0,2 x 48 triệu, khoảng 9,6 triệu, nên 3,1 triệu dead tuple chưa chạm; hạ scale_factor riêng cho bảng này xuống thấp hơn nhiều",
					"n_dead_tup phải bằng số dòng sống (48 triệu) mới đủ kích hoạt, nên cần chờ thêm; hãy đặt autovacuum_naptime nhỏ hơn để kiểm tra thường xuyên",
					"Autovacuum bị tắt cho bảng này vì last_autovacuum cũ hơn 24 giờ; bật lại bằng autovacuum_enabled = true là xong ngay lập tức",
					"Cần tăng shared_buffers vì autovacuum chỉ chạy khi toàn bộ bảng nằm gọn trong bộ đệm và chưa có đủ page nóng trong RAM",
				],
				"answer": 0,
				"explain": "Công thức autovacuum_vacuum_threshold (50) + scale_factor (0,2) x số dòng cho ngưỡng ~9,6 triệu. Bảng lớn nên dọn muộn: hạ scale_factor theo bảng. Naptime chỉ là chu kỳ kiểm tra, không đổi ngưỡng; last_autovacuum cũ không có nghĩa là autovacuum tắt.",
			},
			{
				"id": "pgdr_vac_2",
				"q": "Bảng events phình dù autovacuum chạy đều. Dựa vào output, bạn điều tra pid nào đầu tiên và vì sao?",
				"code": "  pid  |  state              | xact_start             | xmin_age\n-------+---------------------+------------------------+----------\n 8812  | active              | 2026-12-12 09:58:01+07 |       14\n 9120  | idle in transaction | 2026-12-11 22:41:37+07 | 38100000\n 9377  | idle                |                        |\n(xmin_age = age(backend_xmin))",
				"options": [
					"pid 9120: transaction mở từ đêm qua và ghim xmin horizon xa nhất, nên vacuum không xoá được dead tuple mới hơn mốc đó",
					"pid 8812: đang active nên nó chiếm CPU của autovacuum worker và làm vacuum chạy chậm lại trên mọi bảng trong database này",
					"pid 9377: state idle không có xact_start nên nó là kết nối bị treo và giữ lock ngầm lên bảng events chặn autovacuum",
					"Không pid nào đáng ngờ vì xmin_age chỉ có ý nghĩa với kết nối đang active, còn idle in transaction thì không ảnh hưởng vacuum",
				],
				"answer": 0,
				"explain": "Transaction idle in transaction từ đêm qua giữ snapshot/xid cũ (xmin_age lớn nhất) nên dead tuple tạo sau mốc đó không dọn được. pid active có xmin mới, pid idle không giữ transaction. Xử lý: tìm chủ session, pg_terminate_backend nếu phù hợp, và đặt idle_in_transaction_session_timeout.",
			},
			{
				"id": "pgdr_vac_3",
				"q": "Bảng sessions có cột last_seen không nằm trong index. Output dưới nói gì, và hành động đúng là gì?",
				"code": " relname  | n_tup_upd | n_tup_hot_upd | n_tup_newpage_upd\n----------+-----------+---------------+-------------------\n sessions |  10000000 |       1200000 |           8500000",
				"options": [
					"Đa số update không HOT vì page đầy (85% sang page mới); hạ fillfactor cho bảng và giữ vacuum đủ thường xuyên",
					"Đa số update không HOT vì bạn đang sửa cột có index; bỏ hết index thừa của bảng, còn fillfactor thì giữ nguyên 100 để tiết kiệm dung lượng",
					"n_tup_hot_upd quá thấp nghĩa là autovacuum chưa từng chạy; chạy VACUUM FULL một lần là tỷ lệ HOT tự về gần 100 phần trăm",
					"Con số này là bình thường vì HOT chỉ áp dụng cho INSERT; update luôn tạo bản mới ở page khác nên newpage_upd cao là đúng thiết kế",
				],
				"answer": 0,
				"explain": "HOT cần cột không nằm trong index và còn chỗ trong cùng page. n_tup_newpage_upd cao (85%) cho thấy bản mới phải sang page khác vì thiếu chỗ, nên hạ fillfactor (ví dụ 80-90). Nếu newpage_upd thấp mà HOT vẫn thấp thì mới nghi cột có index.",
			},
			{
				"id": "pgdr_vac_4",
				"q": "Bảng orders 40GB, vừa vacuum xong. Kết luận nào đúng với output pgstattuple_approx, và bước tiếp theo hợp lý?",
				"code": " table_len | dead_tuple_percent | approx_free_percent\n-----------+--------------------+---------------------\n 42949672960 |               0.3 |               58.2",
				"options": [
					"Rác đã dọn nhưng chưa trả chỗ cho OS: ~58% là chỗ trống tái sử dụng được; muốn lấy lại đĩa cần pg_repack hoặc partition rồi DROP",
					"Bảng còn 58% dead tuple chưa dọn nên autovacuum đang hỏng; hãy tăng autovacuum_vacuum_cost_limit để lần sau dọn sạch dead tuple",
					"Bảng đang ổn vì dead_tuple_percent thấp thì kích thước tệp trên đĩa chắc chắn cũng đã co lại tương ứng ngay sau vacuum",
					"approx_free_percent cao nghĩa là index bị hỏng; chạy REINDEX là chỗ trống tự quay về hệ điều hành mà không cần khoá bảng",
				],
				"answer": 0,
				"explain": "dead_tuple_percent thấp mà free_percent cao là dấu hiệu bloat đã được vacuum dọn nhưng chưa trả OS: chỗ trống chỉ dùng lại trong chính bảng. Muốn lấy lại đĩa phải viết lại bảng (pg_repack online, VACUUM FULL cần khoá) hoặc partition rồi DROP phần cũ.",
			},
			{
				"id": "pgdr_vac_5",
				"q": "Tuổi xid của database cao và VACUUM FREEZE chạy xong vẫn không giảm. Output này giải thích điều gì?",
				"code": "SELECT datname, age(datfrozenxid) FROM pg_database;\n shop | 1450000000\n\nSELECT gid, prepared, owner FROM pg_prepared_xacts;\n tx_9f2 | 2026-11-02 14:20:11+07 | billing",
				"options": [
					"Prepared transaction tx_9f2 mở 40 ngày ghim xmin horizon nên freeze không tiến; xử lý bằng COMMIT/ROLLBACK PREPARED",
					"datfrozenxid chỉ cập nhật khi restart Postgres nên con số đứng yên là bình thường; hãy lên lịch restart cả cụm hằng đêm để cập nhật",
					"Prepared transaction là bản sao lưu của giao dịch cũ và vô hại; chỉ cần tăng autovacuum_freeze_max_age để tuổi xid tụt xuống",
					"Chỉ role billing mới thấy được tx_9f2 nên vacuum của superuser bị bỏ qua; cần cấp quyền VACUUM cho role billing là xong",
				],
				"answer": 0,
				"explain": "Prepared transaction (2PC) chưa kết thúc giữ xid/snapshot như một transaction dài, nên vacuum không freeze được qua mốc đó. Phải hoàn tất hoặc huỷ nó (xác minh với bên điều phối trước, vì COMMIT hay ROLLBACK đều thay đổi dữ liệu). Nâng ngưỡng chỉ làm nguy cơ wraparound gần hơn.",
			},
		],
	},
	{
		"id": "drill_repl_read_stats",
		"topic": "Scale, Replication & HA",
		"title": "Đọc pg_stat_replication, slot & recovery conflict",
		"summary": "Từ output các view replication, xác định khâu nghẽn (mạng, đĩa, replay), vai trò sync standby và slot sắp mất WAL.",
		"questions": [
			{
				"id": "pgdr_repl_1",
				"q": "Replica s1 trễ khoảng 7 phút nhưng mạng và đĩa của nó ổn. Khâu nào đang nghẽn, và bạn kiểm tra gì tiếp theo?",
				"code": " application_name | sent_lsn   | flush_lsn  | replay_lsn | write_lag | flush_lag | replay_lag\n------------------+------------+------------+------------+-----------+-----------+-----------\n s1               | 5/A0000000 | 5/A0000000 | 5/70000000 | 00:00:00.003 | 00:00:00.005 | 00:07:41",
				"options": [
					"Khâu replay: WAL đã tới và flush kịp nhưng replay tụt ~768MB; kiểm tra query dài gây conflict trên s1",
					"Khâu mạng: sent_lsn bằng flush_lsn nên gói tin mất giữa đường; kiểm tra băng thông mạng và tăng wal_sender_timeout cho primary",
					"Khâu flush đĩa: flush_lag nhỏ chứng tỏ đĩa standby quá chậm nên chưa kịp ghi; thay đĩa nhanh hơn là hết lag",
					"Không khâu nào nghẽn vì write_lag chỉ vài mili giây, nên replay_lag 7 phút chỉ là số đo sai; bỏ qua và theo dõi thêm",
				],
				"answer": 0,
				"explain": "write_lag, flush_lag nhỏ và sent = flush nghĩa là WAL đã nhận và flush nhanh. replay_lsn tụt xa (0x30000000, khoảng 768MB) cho thấy khâu replay: thường do xung đột với query dài (max_standby_streaming_delay) hoặc I/O replay trên standby. Đổi mạng/đĩa không giúp.",
			},
			{
				"id": "pgdr_repl_2",
				"q": "Replica s2 cũng trễ, nhưng output khác. Khâu nghẽn lần này là gì?",
				"code": " application_name | sent_lsn   | write_lsn  | flush_lsn  | replay_lsn | write_lag | flush_lag | replay_lag\n------------------+------------+------------+------------+------------+-----------+-----------+-----------\n s2               | 6/10000000 | 5/F0000000 | 5/F0000000 | 5/EFFFFC00 | 00:00:41  | 00:00:41  | 00:00:42",
				"options": [
					"Khâu truyền hoặc ghi WAL xuống standby: sent vượt xa write/flush (~512MB); kiểm tra mạng và tốc độ ghi đĩa của s2",
					"Khâu replay: replay_lsn thấp hơn sent_lsn nên query dài trên s2 đang chặn replay; hãy tăng max_standby_streaming_delay lên -1",
					"Khâu checkpoint của primary: sent_lsn cao hơn các LSN khác nghĩa là primary chưa checkpoint; giảm checkpoint_timeout xuống 1 phút",
					"Khâu PgBouncer: lag do pool đầy nên WAL chờ ở hàng đợi; tăng default_pool_size để các gói WAL được chuyển nhanh hơn",
				],
				"answer": 0,
				"explain": "Ở đây write_lsn = flush_lsn, replay gần sát flush, còn sent_lsn vượt xa (6/10000000 so với 5/F0000000, ~512MB). Lag nằm ở đoạn gửi/ghi: mạng hoặc đĩa standby. Replay không phải khâu chậm. PgBouncer không nằm trên đường replication.",
			},
			{
				"id": "pgdr_repl_3",
				"q": "synchronous_standby_names = 'FIRST 1 (s2, s1)'. Đọc output và cho biết điều gì xảy ra với commit nếu s2 chết đột ngột?",
				"code": " application_name | sync_priority | sync_state\n------------------+---------------+------------\n s2               |             1 | sync\n s1               |             2 | potential",
				"options": [
					"s1 (potential) được thăng thành sync, commit chỉ chờ s1; ghi không treo, nhưng sau đó cụm chỉ còn một standby đồng bộ",
					"Commit treo vô hạn vì chỉ s2 là sync và potential là async thuần tuý; phải sửa synchronous_standby_names rồi reload mới ghi lại được",
					"s1 vẫn là async nên commit tiếp tục không chờ ai; dữ liệu mới có thể mất nếu primary hỏng ngay sau đó mà không cảnh báo",
					"Postgres tự chuyển synchronous_commit về off cho tới khi s2 quay lại, nên không cần làm gì và dữ liệu vẫn an toàn như cũ",
				],
				"answer": 0,
				"explain": "potential nghĩa là hiện async nhưng có thể thành sync nếu sync hiện tại hỏng (theo thứ tự priority của FIRST). s2 chết thì s1 lên thay, ghi vẫn tiếp tục. Rủi ro còn lại: chỉ còn 1 standby, mất nó nữa là treo, nên cần thêm standby hoặc dùng ANY.",
			},
			{
				"id": "pgdr_repl_4",
				"q": "max_slot_wal_keep_size = 100GB. Slot nào cần xử lý đầu tiên, và slot nào nên dọn?",
				"code": " slot_name   | slot_type | active | wal_status | safe_wal_size\n-------------+-----------+--------+------------+---------------\n standby_a   | physical  | t      | reserved   | 86 GB\n dbz_orders  | logical   | f      | extended   | 9 GB\n old_test    | logical   | f      | lost       |",
				"options": [
					"Cứu dbz_orders trước (inactive, còn 9GB trước khi mất WAL) bằng cách khởi động lại consumer; old_test đã lost nên DROP để dọn",
					"Xoá standby_a trước vì nó là slot vật lý duy nhất đang active và giữ nhiều WAL nhất so với hai slot logical còn lại",
					"Bỏ qua dbz_orders vì wal_status extended nghĩa là an toàn tuyệt đối; chỉ cần DROP old_test và đặt max_slot_wal_keep_size = -1",
					"Chỉ cần chạy pg_wal_replay_resume() trên primary cho mọi slot vì lost nghĩa là slot đang tạm dừng replay và sẽ tự hồi phục",
				],
				"answer": 0,
				"explain": "safe_wal_size 9GB cho dbz_orders nghĩa là ghi thêm khoảng 9GB WAL nữa slot sẽ thành lost; consumer inactive cần được khôi phục ngay. old_test đã lost, không dùng lại được, nên drop. standby_a active và còn 86GB là ổn. Đặt -1 làm mất lưới an toàn.",
			},
			{
				"id": "pgdr_repl_5",
				"q": "Trên standby báo cáo hay bị huỷ. Từ số liệu này, nguyên nhân chính và hướng xử lý có đánh đổi rõ ràng là gì?",
				"code": "SELECT datname, confl_snapshot, confl_lock, confl_bufferpin, confl_deadlock\nFROM pg_stat_database_conflicts WHERE datname = 'shop';\n shop | 412 | 0 | 3 | 0\n\nhot_standby_feedback = off ; max_standby_streaming_delay = 30s",
				"options": [
					"Chủ yếu confl_snapshot: replay cần dọn dòng mà snapshot của báo cáo còn cần; dùng replica riêng cho báo cáo",
					"Chủ yếu confl_lock: báo cáo bị huỷ vì khoá bảng ở standby; cấp thêm quyền LOCK TABLE cho role báo cáo là hết bị huỷ, không cần đổi gì thêm",
					"Con số 412 là lỗi deadlock giữa các báo cáo với nhau; giảm số báo cáo chạy song song và đặt deadlock_timeout dài hơn trên primary",
					"Cần tắt hot_standby: ở chế độ này standby không được phép chạy truy vấn nên mọi truy vấn dài đều bị huỷ theo thiết kế",
				],
				"answer": 0,
				"explain": "confl_snapshot cao là kiểu xung đột điển hình: replay phải xoá dòng mà snapshot của query còn cần. Các nút xoay: nâng max_standby_streaming_delay (replica lag), bật hot_standby_feedback (bloat primary), hoặc replica riêng cho báo cáo. confl_lock và confl_deadlock đều bằng 0.",
			},
		],
	},
	{
		"id": "drill_pool_partition_read",
		"topic": "Scale, Replication & HA",
		"title": "Đọc SHOW POOLS, lỗi prepared statement & EXPLAIN partition",
		"summary": "Phân tích output PgBouncer và plan trên bảng partition để tìm hàng chờ, lỗi mode và partition không được prune.",
		"questions": [
			{
				"id": "pgdr_pool_1",
				"q": "default_pool_size = 20, CPU Postgres chỉ 30%. Từ SHOW POOLS, hướng điều tra hợp lý nhất là gì?",
				"code": " database | user | cl_active | cl_waiting | sv_active | sv_idle | maxwait | pool_mode\n----------+------+-----------+------------+-----------+---------+---------+-----------\n app      | web  |       120 |         85 |        20 |       0 |      12 | transaction",
				"options": [
					"Pool dùng hết 20 connection, 85 client chờ 12 giây: tìm transaction giữ connection lâu (idle in transaction) trước khi tăng pool",
					"sv_idle = 0 nghĩa là PgBouncer thiếu RAM; tăng RAM cho máy chạy PgBouncer rồi khởi động lại thì hàng chờ sẽ tự biến mất",
					"cl_active quá cao: giảm max_client_conn xuống 20 cho khớp pool để các client dư bị từ chối ngay thay vì phải xếp hàng chờ",
					"pool_mode = transaction là nguyên nhân gây chờ; chuyển sang session mode để mỗi client có connection riêng thì hết cl_waiting",
				],
				"answer": 0,
				"explain": "sv_active = 20 = pool_size, sv_idle = 0, cl_waiting 85 và maxwait 12s: connection đang bị giữ. Trong khi CPU thấp, nghĩa là transaction đứng chờ thứ gì ngoài DB (idle in transaction, gọi API trong transaction). Tăng pool vô tội vạ chuyển áp lực sang Postgres; session mode còn tệ hơn.",
			},
			{
				"id": "pgdr_pool_2",
				"q": "Sau khi chuyển ứng dụng qua PgBouncer transaction mode, thỉnh thoảng gặp lỗi dưới đây. Nguyên nhân và cách xử lý?",
				"code": "ERROR:  prepared statement \"S_1\" does not exist",
				"options": [
					"Driver prepare ở một server connection rồi execute ở connection khác; đặt max_prepared_statements khác 0 hoặc tắt server-side prepare",
					"Postgres tự xoá prepared statement sau 30 giây không dùng; hãy tăng idle_session_timeout để statement sống lâu hơn giữa các request",
					"Bảng bị DROP giữa chừng nên plan cũ không còn; chạy ANALYZE toàn bộ database để tạo lại các prepared statement đã mất",
					"Lỗi này chỉ xảy ra khi dùng SQL-level PREPARE; chuyển sang giao thức extended thì PgBouncer luôn nhớ statement ở mọi mode",
				],
				"answer": 0,
				"explain": "Ở transaction mode mỗi transaction có thể rơi vào server connection khác, nên statement đã prepare ở connection A không tồn tại ở B. PgBouncer hỗ trợ prepared statement giao thức khi max_prepared_statements khác 0; SQL-level PREPARE/EXECUTE thì không được theo dõi. Hoặc cấu hình driver tắt server-side prepare.",
			},
			{
				"id": "pgdr_pool_3",
				"q": "Bảng events partition theo tháng, 36 partition. Truy vấn này chậm và plan như dưới. Vì sao không có pruning?",
				"code": "EXPLAIN SELECT * FROM events WHERE user_id = 7;\n Append\n   -> Index Scan using events_2024_01_user_idx on events_2024_01\n   -> Index Scan using events_2024_02_user_idx on events_2024_02\n   ... (36 partition)",
				"options": [
					"Điều kiện không chứa partition key created_at nên planner xét mọi partition; thêm cận created_at hoặc chấp nhận quét cả 36 index",
					"Partition pruning chỉ hoạt động với index kiểu Hash; đổi mọi index của các partition từ B-Tree sang Hash là pruning bật lên",
					"Cần tăng enable_partition_pruning lên mức cao hơn vì giá trị mặc định chỉ prune tối đa 12 partition cho mỗi truy vấn",
					"Append luôn quét hết mọi partition ở mọi truy vấn; pruning chỉ có tác dụng khi dùng DELETE và UPDATE chứ không dùng cho SELECT",
				],
				"answer": 0,
				"explain": "Pruning dựa trên điều kiện của partition key. user_id không phải key nên mọi partition đều có thể chứa dòng khớp. Cách xử lý: thêm điều kiện thời gian, hoặc thiết kế lại key, hoặc chấp nhận quét nhiều index nhỏ. enable_partition_pruning là boolean, không có giới hạn 12.",
			},
			{
				"id": "pgdr_pool_4",
				"q": "Truy vấn dùng now() cho ra plan này. Dòng 'Subplans Removed' cho biết điều gì?",
				"code": "EXPLAIN (ANALYZE) SELECT * FROM events\nWHERE created_at >= now() - interval '7 days';\n Append\n   Subplans Removed: 33\n   -> Index Scan ... on events_2026_11\n   -> Index Scan ... on events_2026_12\n   -> Index Scan ... on events_2027_01",
				"options": [
					"33 partition bị loại lúc khởi động executor (runtime pruning) vì now() chỉ biết khi chạy; pruning vẫn hoạt động tốt",
					"33 partition bị lỗi và bị bỏ qua; kết quả truy vấn thiếu dữ liệu nên cần ATTACH lại các partition đó để query đầy đủ trở lại",
					"33 index bị planner bỏ vì lỗi thời; chạy REINDEX trên bảng cha thì dòng Subplans Removed sẽ biến mất và plan nhanh hơn",
					"33 worker song song bị huỷ do thiếu max_parallel_workers; tăng tham số đó thì không còn Subplans Removed trong plan",
				],
				"answer": 0,
				"explain": "now() là hàm stable nên giá trị chỉ biết lúc thực thi; Postgres vẫn prune ở lúc khởi động executor và hiển thị 'Subplans Removed: N' trên node Append. Đây là pruning thành công, không phải lỗi.",
			},
			{
				"id": "pgdr_pool_5",
				"q": "Lệnh ATTACH PARTITION trên bảng đang chạy production mất hàng chục giây và chặn truy vấn vào partition mới. Cách làm đúng để tránh?",
				"code": "ALTER TABLE events ATTACH PARTITION events_2027_01\n  FOR VALUES FROM ('2027-01-01') TO ('2027-02-01');\n-- events_2027_01 đã nạp sẵn 120 triệu dòng, chưa có ràng buộc nào",
				"options": [
					"Thêm trước CHECK khớp đúng khoảng giá trị để Postgres khỏi quét kiểm tra khi attach, rồi bỏ CHECK dư thừa sau khi attach xong",
					"Chạy ATTACH trong transaction và gọi SET LOCAL lock_timeout = 0 để lệnh chiếm trọn khoá, nhờ đó phần quét kiểm tra xong nhanh hơn",
					"Dùng VACUUM FULL trên partition mới trước khi attach để các dòng nằm đúng khoảng giá trị mà không cần kiểm tra lại",
					"Đổi partition key sang cột id: ATTACH theo khoảng id không phải quét kiểm tra vì id tăng dần theo thời gian ghi vào bảng",
				],
				"answer": 0,
				"explain": "Với bảng thường, ATTACH quét toàn bộ để kiểm ràng buộc partition, giữ khoá ACCESS EXCLUSIVE trên partition đó. Có sẵn CHECK khớp ràng buộc thì bước quét bị bỏ qua; sau attach nên bỏ CHECK vì dư. Các lựa chọn khác không bỏ được bước quét.",
			},
		],
	},
]

DEEPS = [
	{
		"id": "cs_pg_autovac_freeze_debt",
		"topic": "MVCC & Vacuum",
		"level": "adv",
		"title": "Case Study: Autovacuum không theo kịp — cost delay, nợ freeze và vacuum chống wraparound giữa giờ cao điểm",
		"sections": [
			[
				"1. Bối cảnh & triệu chứng",
				"Hệ thống sổ cái của một ví điện tử (số liệu dưới đây là ví dụ minh hoạ). Bảng ledger_entries nặng khoảng 3TB cộng 1,5TB index, ghi liên tục cả ngày, chủ yếu INSERT kèm UPDATE trạng thái bút toán. Sau 6 tháng vận hành bình thường, ba triệu chứng xuất hiện gần như cùng lúc: (1) truy vấn tra cứu theo tài khoản chậm dần, plan vẫn dùng index nhưng đọc nhiều page hơn; (2) kích thước bảng và index tăng nhanh hơn lượng dữ liệu thật; (3) mỗi tuần có một tiến trình autovacuum mang nhãn 'to prevent wraparound' chạy hàng chục giờ trên chính bảng này, trúng giờ cao điểm, đẩy I/O lên cao và p99 của API tăng. Dashboard cảnh báo age(datfrozenxid) của database ở mức cao và còn đang tăng.",
			],
			[
				"2. Chẩn đoán: đọc cái gì, theo thứ tự nào",
				"Bước 1, kiểm tra autovacuum có chạy không: pg_stat_user_tables cho ledger_entries cho thấy last_autovacuum mới (vài giờ trước) và autovacuum_count tăng đều, nên không phải do bị tắt. Bước 2, kiểm tra nó có dọn được không: pg_stat_activity và pg_replication_slots không có transaction treo hay slot cũ, nên xmin horizon không bị ghim. Bước 3, nhìn tốc độ: pg_stat_progress_vacuum trong lúc vacuum chạy cho thấy phase 'vacuuming indexes' lặp lại nhiều lượt (cột index_vacuum_count tăng) và heap_blks_scanned tiến rất chậm so với heap_blks_total. Bước 4, so ngưỡng: n_dead_tup lúc autovacuum kích hoạt luôn xấp xỉ 50 + 0,2 x số dòng, tức hàng chục triệu dead tuple trước mỗi lượt dọn. Bước 5, xem log_autovacuum_min_duration: mỗi lượt dọn kéo dài nhiều giờ, kết thúc thì dead tuple lại đã tích đủ cho lượt tiếp theo, tức là vacuum chạy gần như liên tục mà vẫn không bắt kịp.",
			],
			[
				"3. Nguyên nhân gốc (cơ chế vật lý)",
				"Có ba cơ chế cộng dồn. Một, ngưỡng kích hoạt tính theo tỷ lệ bảng (scale_factor 0,2) nên bảng khổng lồ phải tích rất nhiều rác mới được dọn, mỗi lượt dọn vì thế rất lớn. Hai, autovacuum bị bóp tốc độ bởi cost-based delay: mỗi page chạm vào tính cost, đủ cost_limit thì ngủ cost_delay (mặc định 2ms). Ngân sách cost được chia cho mọi worker đang chạy, nên ai đó tăng autovacuum_max_workers lên 10 chỉ chia mỏng ngân sách chứ không làm vacuum nhanh hơn. Ba, nếu bộ nhớ chứa danh sách dead tuple (autovacuum_work_mem hoặc maintenance_work_mem) nhỏ so với số dead tuple, vacuum phải quét lại toàn bộ index nhiều lượt; với 1,5TB index, mỗi lượt là hàng giờ I/O. Hệ quả cuối: tuổi relfrozenxid của bảng tăng tới autovacuum_freeze_max_age, autovacuum chống wraparound khởi chạy, đây là kiểu aggressive vacuum không nhường lock như vacuum thường và quét cả các page chưa all-frozen, nên nặng nhất đúng lúc ta kém khả năng chịu tải nhất.",
			],
			[
				"4. Phương án A/B/C",
				"A) Tăng autovacuum_max_workers và vacuum_cost_limit toàn cụm: dễ làm, nhưng max_workers cần restart, và nâng cost toàn cụm làm mọi bảng nhỏ cũng vacuum mạnh tay, ảnh hưởng I/O của workload khác. B) Tune riêng cho bảng nóng: hạ scale_factor để dọn thường xuyên với mỗi lượt nhỏ, nâng cost_limit riêng bảng, tăng autovacuum_work_mem để giảm số lượt quét index, kèm VACUUM FREEZE chủ động vào giờ thấp điểm để trả nợ freeze trước khi vacuum chống wraparound tự nổ. Không cần restart, rollback bằng ALTER TABLE ... RESET. C) Partition theo thời gian: dữ liệu cũ bất biến, freeze một lần rồi các page all-frozen được bỏ qua ở những lần sau; DROP partition cũ thay DELETE. Hiệu quả nhất về dài hạn nhưng cần thay đổi schema, backfill và thay đổi khoá chính (phải chứa cột partition).",
			],
			[
				"5. Cách chọn và vì sao",
				"Chọn B ngay trong tuần, C trong quý. B giải quyết đúng nút thắt (ngưỡng quá thưa, ngân sách cost, số lượt quét index) với rủi ro thấp và đo được kết quả trong vài ngày. Ta không chọn A vì thay đổi toàn cụm khó dự đoán và không nhắm vào bảng gây bệnh. C là đích đến vì bản chất dữ liệu sổ cái là append-only theo thời gian, nhưng cần kế hoạch migration riêng (expand and contract) nên không thể là phương án cứu hoả. Cần nhớ rằng B không thể thay thế việc giải phóng horizon: nếu có transaction treo hay slot cũ, mọi tinh chỉnh đều vô nghĩa, nên kiểm tra horizon luôn là bước đầu của runbook.",
			],
			[
				"6. Rollout, rollback, đo lại",
				"Rollout theo thứ tự: (1) bật log_autovacuum_min_duration = 0 cho bảng để có số liệu nền; (2) ALTER TABLE ledger_entries SET (autovacuum_vacuum_scale_factor = 0.02, autovacuum_vacuum_cost_limit = 2000); (3) tăng autovacuum_work_mem trong giới hạn RAM đã tính (mỗi worker dùng một phần riêng); (4) đêm thấp điểm chạy VACUUM (FREEZE, VERBOSE) có kiểm soát bằng cost_limit tạm thời, theo dõi bằng pg_stat_progress_vacuum. Rollback: ALTER TABLE ... RESET (autovacuum_vacuum_scale_factor, autovacuum_vacuum_cost_limit) trả về mặc định. Đo lại sau 3 và 7 ngày: thời lượng mỗi lượt autovacuum phải ngắn đi, n_dead_tup tại thời điểm vacuum kích hoạt phải thấp hơn nhiều, age(relfrozenxid) của bảng phải giảm sau mỗi lần freeze, và I/O giờ cao điểm không còn dốc lên đều đặn mỗi tuần. Nếu I/O của autovacuum chiếm quá nhiều, giảm cost_limit từng nấc chứ không tắt.",
			],
			[
				"7. Bài học & bẫy khi phỏng vấn",
				"Bài học: (1) tắt autovacuum không bao giờ giải quyết vấn đề wraparound, vì vacuum chống wraparound vẫn chạy; (2) tăng số worker không tăng tổng tốc độ vì cost limit được chia; (3) scale_factor là tỷ lệ, bảng càng to càng cần hạ; (4) vacuum 'chạy' khác với vacuum 'dọn được': luôn kiểm xmin horizon. Bẫy phỏng vấn: khi được hỏi 'bảng bloat thì làm gì', ứng viên yếu nói ngay VACUUM FULL; ứng viên mạnh hỏi ngược dead tuple có đang bị ghim không, đo bằng pgstattuple_approx, rồi mới chọn giữa tune autovacuum, pg_repack hay partition. Một bẫy khác là nâng autovacuum_freeze_max_age lên cao để vacuum chống wraparound ít xảy ra: việc đó chỉ dồn nợ về một thời điểm nặng hơn.",
			],
		],
		"diagram": (
			"scale_factor 0.2 -> rác tích lớn -> mỗi lượt vacuum khổng lồ\n"
			"        │                               │\n"
			"        │            cost_limit chia cho mọi worker\n"
			"        ▼                               ▼\n"
			" vacuum chạy chậm, quét index nhiều lượt\n"
			"        │\n"
			"        ▼\n"
			" relfrozenxid già -> anti-wraparound vacuum\n"
			"        │            (giữa giờ cao điểm!)\n"
			"        ▼\n"
			" Fix: scale_factor nhỏ + cost_limit riêng\n"
			"      + VACUUM FREEZE giờ rảnh + partition"
		),
		"code": (
			"-- 1) Đang nợ bao nhiêu?\n"
			"SELECT relname, n_live_tup, n_dead_tup, last_autovacuum, autovacuum_count\n"
			"FROM pg_stat_user_tables WHERE relname = 'ledger_entries';\n"
			"\n"
			"-- 2) Tuổi xid của bảng và database\n"
			"SELECT c.oid::regclass AS tbl, age(c.relfrozenxid) AS xid_age\n"
			"FROM pg_class c WHERE c.relkind = 'r'\n"
			"ORDER BY 2 DESC LIMIT 5;\n"
			"SELECT datname, age(datfrozenxid) FROM pg_database ORDER BY 2 DESC;\n"
			"\n"
			"-- 3) Tune riêng bảng nóng\n"
			"ALTER TABLE ledger_entries SET (\n"
			"  autovacuum_vacuum_scale_factor = 0.02,\n"
			"  autovacuum_vacuum_cost_limit = 2000\n"
			");\n"
			"\n"
			"-- 4) Trả nợ freeze vào giờ rảnh\n"
			"VACUUM (FREEZE, VERBOSE) ledger_entries;\n"
			"\n"
			"-- 5) Rollback\n"
			"ALTER TABLE ledger_entries RESET (\n"
			"  autovacuum_vacuum_scale_factor, autovacuum_vacuum_cost_limit);"
		),
		"qa_q": "Sau khi tune, autovacuum chạy thường xuyên hơn nhưng I/O của khách hàng tăng và p99 xấu đi. Đồng thời bảng vẫn phải trả nợ freeze. Bạn cân bằng hai yêu cầu này thế nào?",
		"qa_a": "Tôi tách hai việc. Việc dọn dead tuple hằng ngày giữ ngân sách vừa phải (cost_limit theo bảng, tăng từng nấc rồi đo), ưu tiên nhiều lượt nhỏ hơn một lượt lớn. Việc trả nợ freeze là việc có hạn chót nên tôi chủ động VACUUM FREEZE vào cửa sổ thấp điểm với cost cao hơn, theo dõi bằng pg_stat_progress_vacuum, để vacuum chống wraparound không có cơ hội tự nổ giữa giờ cao điểm. Với dữ liệu cũ bất biến, tôi partition theo thời gian: sau khi freeze một lần các partition cũ được bỏ qua ở các lần sau. Cuối cùng tôi đặt alert theo age(relfrozenxid) ở mức thấp hơn nhiều so với autovacuum_freeze_max_age để có thời gian phản ứng.",
	},
	{
		"id": "cs_pg_logical_upgrade_sequence",
		"topic": "Scale, Replication & HA",
		"level": "adv",
		"title": "Case Study: Nâng major version bằng logical replication — cutover thành công nhưng INSERT đầu tiên trùng khoá",
		"sections": [
			[
				"1. Bối cảnh & triệu chứng",
				"Một sàn thương mại điện tử cần nâng Postgres lên major version mới, database khoảng 1,5TB (số liệu minh hoạ), cho phép downtime tối đa vài phút. pg_upgrade với --link cần cả cụm dừng trong thời gian dài hơn mức cho phép nên team chọn logical replication sang một cụm mới. Rehearsal trên môi trường staging diễn ra suôn sẻ: dữ liệu khớp, số dòng khớp. Đêm cutover thật, ứng dụng trỏ sang cụm mới, kiểm tra nhanh các trang đọc đều đúng. Mười giây sau, tỷ lệ lỗi tạo đơn hàng vọt lên: mọi INSERT vào orders đều trả duplicate key value violates unique constraint orders_pkey (SQLSTATE 23505). Đọc thì đúng, ghi thì hỏng hoàn toàn.",
			],
			[
				"2. Chẩn đoán",
				"Câu hỏi đầu tiên: khoá nào bị trùng? Log cho thấy Key (id)=(3) already exists, rồi (4), (5)... Truy vấn SELECT max(id) FROM orders trên cụm mới trả 48213350, trong khi nextval của orders_id_seq trên cụm mới chỉ trả những số rất nhỏ rồi tăng dần từng bước: mỗi lần INSERT thất bại vẫn tiêu một giá trị sequence. Kiểm tra last_value trên cụm cũ cho kết quả khoảng 48 triệu. Kết luận: dữ liệu bảng đã được replicate nhưng đối tượng sequence thì không. Cụm mới giữ giá trị khởi tạo của sequence (schema-only restore không mang theo giá trị), không theo kịp hàng chục triệu đơn đã sinh ra ở cụm cũ.",
			],
			[
				"3. Nguyên nhân gốc",
				"Theo tài liệu logical replication: dữ liệu của cột serial/identity được replicate như một phần dữ liệu bảng, nhưng bản thân sequence không replicate các thay đổi tăng dần. Subscriber chỉ giữ giá trị sequence tại thời điểm tạo. Khi subscriber chỉ để đọc thì vô hại, nhưng khi chuyển sang làm primary, nextval cấp lại những id đã tồn tại. Đây không phải bug mà là giới hạn đã được ghi trong tài liệu và bị bỏ sót trong checklist. Rehearsal trên staging không phát hiện vì chỉ kiểm tra các trang đọc và đối chiếu số dòng, không thử một lệnh INSERT nào sau khi trỏ ứng dụng sang cụm mới.",
			],
			[
				"4. Phương án xử lý A/B/C",
				"A) Nhích sequence lên ngay trên cụm mới bằng setval với max(id) cộng biên an toàn rồi mở lại ghi: nhanh nhất, rủi ro thấp, để lại khoảng trống id (vô hại với khoá chính). B) Quay lại cụm cũ: chỉ khả thi nếu cụm cũ chưa nhận thay đổi và còn ghi được; nếu cụm mới đã nhận đơn hàng thì mất dữ liệu hoặc phải đồng bộ ngược, nên đây là phương án tệ nhất. C) Đổi cột id sang UUID hoặc sequence có bước nhảy lẻ chẵn: giải pháp dài hạn cho kiến trúc nhiều node ghi, nhưng là migration lớn và hoàn toàn không phù hợp với một sự cố cutover.",
			],
			[
				"5. Cách chọn: nhích sequence, kèm thêm vào runbook",
				"Chọn A ngay lập tức: tạm dừng ghi ở tầng ứng dụng hoặc PgBouncer, với mỗi bảng có sequence chạy setval trên cụm mới đặt giá trị bằng max(id) cộng biên (ví dụ 1000 hoặc lớn hơn tốc độ sinh id trong cửa sổ cutover), rồi mở ghi. Sau sự cố, cập nhật runbook cutover thành các bước bắt buộc theo thứ tự: (1) dừng ghi; (2) chờ lag về 0, so confirmed_flush_lsn của slot với pg_current_wal_lsn() trên publisher; (3) nhích TẤT CẢ sequence (liệt kê từ pg_sequences, không chỉ bảng quan trọng); (4) kiểm tra DDL đã khớp, bảng có replica identity, và không có large object; (5) mới trỏ ứng dụng sang cụm mới. Bước (3) thành một script có kiểm tra tự động: mọi sequence last_value phải lớn hơn max cột tương ứng.",
			],
			[
				"6. Rollout, rollback, đo lại",
				"Rollout: chạy script nhích sequence, mở ghi từng phần (canary 5% lưu lượng), theo dõi tỷ lệ lỗi 23505 trong log và dashboard. Rollback: nếu cụm mới có lỗi nghiêm trọng khác, cần đường lui thật sự. Cách thiết kế là dựng trước reverse replication (cụm mới là publisher, cụm cũ là subscriber) và chỉ mở ghi khi nó đã chạy, để cụm cũ luôn bắt kịp; hoặc giữ cụm cũ ở chế độ chỉ đọc, chấp nhận mất các giao dịch trong cửa sổ cutover. Cả hai đều phải được diễn tập trước, vì reverse replication cũng gặp đúng các giới hạn: DDL, sequence, large object. Đo lại: kiểm đối soát số dòng và checksum theo lô giữa hai cụm, theo dõi slot trên cụm cũ cho tới khi ngừng dùng và DROP slot để WAL không bị giữ vô thời hạn.",
			],
			[
				"7. Bài học & bẫy khi phỏng vấn",
				"Bài học: logical replication sao chép dữ liệu bảng chứ không sao chép trạng thái cụm: sequence, DDL, large object, role, extension đều nằm ngoài. Checklist cutover phải liệt kê từng thứ. Rehearsal phải có tải ghi giả lập, nếu không không lộ ra lỗi phụ thuộc thời gian. Bẫy phỏng vấn: ứng viên nói 'dùng logical replication nên cutover không downtime', bỏ qua đoạn đóng băng ghi, chờ lag về 0 và nhích sequence. Ứng viên mạnh kể được thứ tự các bước, nhắc tới replica identity, xung đột làm apply dừng và slot giữ WAL trên publisher nếu subscriber lỗi, và nói rõ đường rollback.",
			],
		],
		"diagram": (
			"Publisher (cũ)            Subscriber (mới)\n"
			"orders: 48.213.350 dòng ──▶ orders: 48.213.350 dòng  OK\n"
			"orders_id_seq = 48.213.350    orders_id_seq = 1..5 (mới)\n"
			"       │   (sequence KHÔNG replicate)\n"
			"       ▼\n"
			"cutover: nextval() -> 1, 2, 3... id đã tồn tại\n"
			"       ▼\n"
			"INSERT -> 23505 duplicate key orders_pkey\n"
			"Fix: setval(seq, max(id) + biên an toàn)"
		),
		"code": (
			"-- Publisher (cụm cũ)\n"
			"CREATE PUBLICATION pub_all FOR ALL TABLES;\n"
			"\n"
			"-- Subscriber (cụm mới), sau khi restore schema-only\n"
			"CREATE SUBSCRIPTION sub_upgrade\n"
			"  CONNECTION 'host=<OLD_HOST> dbname=shop user=repl'\n"
			"  PUBLICATION pub_all;\n"
			"\n"
			"-- Cutover: đã dừng ghi, kiểm tra lag trên publisher\n"
			"SELECT slot_name, confirmed_flush_lsn, pg_current_wal_lsn()\n"
			"FROM pg_replication_slots;\n"
			"\n"
			"-- Subscriber: nhích sequence trước khi mở ghi\n"
			"SELECT setval('orders_id_seq', (SELECT max(id) FROM orders) + 1000);"
		),
		"qa_q": "Giả sử bạn chọn nhích sequence bằng setval(max(id) + 1000) nhưng ứng dụng cũ vẫn còn vài instance ghi vào cụm cũ trong 30 giây sau cutover. Rủi ro là gì và bạn đảm bảo điều gì trước khi mở ghi ở cụm mới?",
		"qa_a": "Rủi ro là split brain ở tầng ứng dụng: hai cụm cùng nhận ghi, dữ liệu rẽ nhánh và các id sinh ra ở cụm cũ sau thời điểm đóng băng sẽ không được đưa sang cụm mới (hoặc va chạm với id mới). Trước khi mở ghi tôi phải bảo đảm cụm cũ thật sự không còn nhận ghi: chuyển cụm cũ sang read-only (default_transaction_read_only hoặc revoke quyền ghi của role ứng dụng), ngắt kết nối còn lại, rồi đợi lag về 0 mới nhích sequence và trỏ PgBouncer sang cụm mới. Biên +1000 chỉ che khoảng cách nhỏ, không thay thế việc chặn ghi ở cụm cũ.",
	},
]

LABS = [
	{
		"id": "lb_pg_vac_trigger_sim",
		"topic": "MVCC & Vacuum",
		"level": "mid",
		"title": "Mô phỏng: bảng nào đã vượt ngưỡng autovacuum",
		"task": "Bảng tbl_stats(relname, n_live_tup, n_dead_tup) mô phỏng pg_stat_user_tables.\nVới autovacuum mặc định (threshold 50, scale_factor 0.2), viết SELECT relname của các bảng ĐÃ vượt ngưỡng kích hoạt (n_dead_tup > 50 + 0.2 x n_live_tup), sắp theo relname.",
		"starter": "SELECT relname FROM tbl_stats\nWHERE n_dead_tup > 0.2 * n_live_tup\nORDER BY relname;",
		"hints": [
			"Ngưỡng của Postgres gồm HAI phần: base threshold cộng phần tỷ lệ theo số dòng sống.",
			"WHERE n_dead_tup > 50 + 0.2 * n_live_tup: phần 50 quan trọng với bảng nhỏ.",
		],
		"solution": "SELECT relname FROM tbl_stats\nWHERE n_dead_tup > 50 + 0.2 * n_live_tup\nORDER BY relname;",
		"explain": "Công thức thật là autovacuum_vacuum_threshold + autovacuum_vacuum_scale_factor x số dòng. Bỏ phần 50 làm bảng nhỏ (100 dòng, 25 dead) bị coi là đã tới ngưỡng trong khi thật ra chưa (ngưỡng là 70). Ngược lại bảng lớn cần rất nhiều dead tuple mới tới ngưỡng, nên scale_factor thường phải hạ riêng theo bảng.",
		"checks": {
			"must": [
				["FROM\\s+tbl_stats", "đọc từ tbl_stats"],
				["(50\\s*\\+\\s*(0?\\.2\\s*\\*\\s*n_live_tup|n_live_tup\\s*\\*\\s*0?\\.2)|(0?\\.2\\s*\\*\\s*n_live_tup|n_live_tup\\s*\\*\\s*0?\\.2)\\s*\\+\\s*50)", "ngưỡng = 50 + 0.2 x n_live_tup"],
			],
			"forbid": [],
		},
		"sql_run": {
			"setup": "CREATE TABLE tbl_stats(relname TEXT, n_live_tup INTEGER, n_dead_tup INTEGER);\nINSERT INTO tbl_stats VALUES ('orders', 1000000, 150000), ('tiny', 100, 25), ('events', 5000000, 1200000), ('users', 200000, 30000), ('ledger', 800000, 170000);",
			"expect": [["events"], ["ledger"]],
			"ordered": True,
		},
	},
	{
		"id": "lb_pg_freeze_risk_sim",
		"topic": "MVCC & Vacuum",
		"level": "mid",
		"title": "Mô phỏng: bảng nào đã dùng từ 80% autovacuum_freeze_max_age",
		"task": "Bảng tbl_age(relname, age_xid) mô phỏng tuổi relfrozenxid. autovacuum_freeze_max_age = 200000000.\nViết SELECT relname và pct (phần trăm age_xid so với 200000000, làm tròn 1 chữ số thập phân) cho các bảng đạt từ 80% trở lên, sắp theo age_xid giảm dần.",
		"starter": "SELECT relname, age_xid FROM tbl_age\nWHERE age_xid > 160000000;",
		"hints": [
			"pct = round(100.0 * age_xid / 200000000, 1). Dùng 100.0 để không bị chia số nguyên.",
			"Điều kiện từ 80% trở lên là age_xid >= 160000000; ORDER BY age_xid DESC.",
		],
		"solution": "SELECT relname,\n\tround(100.0 * age_xid / 200000000, 1) AS pct\nFROM tbl_age\nWHERE age_xid >= 160000000\nORDER BY age_xid DESC;",
		"explain": "Tuổi xid chạm autovacuum_freeze_max_age thì autovacuum chống wraparound được ép chạy. Theo dõi theo phần trăm của ngưỡng này, cảnh báo sớm ở 50-80%, cho bạn thời gian chủ động VACUUM FREEZE giờ thấp điểm. Lỗi hay gặp: chia số nguyên (100 * a / b) cho kết quả 0 hoặc làm tròn sai, và dùng > thay >= bỏ sót bảng nằm đúng ngưỡng.",
		"checks": {
			"must": [
				["round\\s*\\(", "làm tròn pct bằng round(...)"],
				["200000000", "chia cho autovacuum_freeze_max_age (200000000)"],
				["ORDER\\s+BY\\s+age_xid\\s+DESC", "ORDER BY age_xid DESC"],
			],
			"forbid": [],
		},
		"sql_run": {
			"setup": "CREATE TABLE tbl_age(relname TEXT, age_xid INTEGER);\nINSERT INTO tbl_age VALUES ('events', 190000000), ('ledger', 165000000), ('users', 90000000), ('audit', 160000000), ('logs', 159999999);",
			"expect": [["events", 95.0], ["ledger", 82.5], ["audit", 80.0]],
			"ordered": True,
		},
	},
	{
		"id": "lb_pg_lag_bottleneck_sim",
		"topic": "Scale, Replication & HA",
		"level": "mid",
		"title": "Mô phỏng: replica trễ ở khâu nào (mạng/đĩa hay replay)",
		"task": "Bảng repl_lag(application_name, sent_lsn, flush_lsn, replay_lsn) có LSN quy đổi ra MB.\nChỉ xét replica tụt hơn 100MB (sent_lsn - replay_lsn > 100). Trả application_name và stage: 'network_or_disk' nếu sent_lsn - flush_lsn lớn hơn flush_lsn - replay_lsn, ngược lại 'replay'. Sắp theo application_name.",
		"starter": "SELECT application_name FROM repl_lag\nORDER BY application_name;",
		"hints": [
			"Khâu nghẽn nằm ở khoảng cách lớn nhất: gửi tới flush (mạng/đĩa) hay flush tới replay.",
			"CASE WHEN sent_lsn - flush_lsn > flush_lsn - replay_lsn THEN 'network_or_disk' ELSE 'replay' END AS stage, kèm WHERE sent_lsn - replay_lsn > 100.",
		],
		"solution": "SELECT application_name,\n\tCASE WHEN sent_lsn - flush_lsn > flush_lsn - replay_lsn\n\t\tTHEN 'network_or_disk' ELSE 'replay' END AS stage\nFROM repl_lag\nWHERE sent_lsn - replay_lsn > 100\nORDER BY application_name;",
		"explain": "Trên Postgres thật bạn dùng pg_wal_lsn_diff giữa sent_lsn, flush_lsn, replay_lsn của pg_stat_replication. Gap lớn giữa sent và flush: WAL chưa tới hoặc chưa ghi xuống đĩa standby (mạng, I/O). Gap lớn giữa flush và replay: WAL đã an toàn nhưng chưa được áp dụng (xung đột với query dài, replay chậm). Chỉ nhìn tổng độ trễ sẽ chẩn đoán sai khâu.",
		"checks": {
			"must": [
				["CASE\\s+WHEN", "dùng CASE WHEN để gán nhãn khâu nghẽn"],
				["sent_lsn\\s*-\\s*flush_lsn", "so sánh khoảng sent - flush"],
				["flush_lsn\\s*-\\s*replay_lsn", "so sánh khoảng flush - replay"],
			],
			"forbid": [],
		},
		"sql_run": {
			"setup": "CREATE TABLE repl_lag(application_name TEXT, sent_lsn INTEGER, flush_lsn INTEGER, replay_lsn INTEGER);\nINSERT INTO repl_lag VALUES ('s1', 1000, 990, 400), ('s2', 1000, 500, 490), ('s3', 1000, 1000, 950);",
			"expect": [["s1", "replay"], ["s2", "network_or_disk"]],
			"ordered": True,
		},
	},
	{
		"id": "lb_pg_autovac_cost_table",
		"topic": "MVCC & Vacuum",
		"level": "adv",
		"title": "Vacuum chậm vì cost budget: tune riêng bảng ledger",
		"task": "Bảng ledger rất lớn, autovacuum chạy mãi không kịp. Có người tăng autovacuum_max_workers lên 10 mà không đỡ.\nDùng ALTER TABLE ledger SET (...) đặt autovacuum_vacuum_cost_limit = 2000 và autovacuum_vacuum_scale_factor = 0.02. Không đụng max_workers, không tắt autovacuum.",
		"starter": "ALTER SYSTEM SET autovacuum_max_workers = 10;",
		"hints": [
			"Cost limit được chia cho các worker đang chạy, nên thêm worker không tăng tổng tốc độ. Tune theo bảng bằng storage parameter.",
			"ALTER TABLE ledger SET (autovacuum_vacuum_cost_limit = 2000, autovacuum_vacuum_scale_factor = 0.02);",
		],
		"solution": "ALTER TABLE ledger SET (\n\tautovacuum_vacuum_cost_limit = 2000,\n\tautovacuum_vacuum_scale_factor = 0.02\n);",
		"explain": "Tốc độ autovacuum bị giới hạn bởi cost budget dùng chung: mỗi page chạm vào tính cost, đủ cost_limit thì ngủ cost_delay. Thêm worker chỉ chia nhỏ ngân sách (và đổi max_workers còn cần restart). Nâng cost_limit và hạ scale_factor riêng cho bảng nóng vừa dọn sớm hơn vừa nhanh hơn, mà không làm các bảng khác tốn I/O thêm. Hãy đo I/O sau khi chỉnh.",
		"checks": {
			"must": [
				["ALTER\\s+TABLE\\s+ledger\\s+SET\\s*\\(", "ALTER TABLE ledger SET (...)"],
				["autovacuum_vacuum_cost_limit\\s*=\\s*([4-9]\\d{2}|\\d{4,})", "autovacuum_vacuum_cost_limit tăng (>= 400)"],
				["autovacuum_vacuum_scale_factor\\s*=\\s*0?\\.0\\d*", "autovacuum_vacuum_scale_factor nhỏ (vd 0.02)"],
			],
			"forbid": [
				["autovacuum_max_workers", "tăng max_workers không làm vacuum nhanh hơn"],
				["autovacuum_enabled\\s*=\\s*(false|off)", "không tắt autovacuum"],
				["VACUUM\\s+FULL", "VACUUM FULL khoá ACCESS EXCLUSIVE"],
			],
		},
	},
	{
		"id": "lb_pg_freeze_age_query",
		"topic": "MVCC & Vacuum",
		"level": "adv",
		"title": "Truy vấn 5 bảng có tuổi xid cao nhất so với freeze_max_age",
		"task": "Viết truy vấn trên pg_class (relkind IN ('r','m')) trả về c.oid::regclass AS tbl, age(c.relfrozenxid) AS xid_age và pct_of_max = phần trăm xid_age so với current_setting('autovacuum_freeze_max_age')::int (round 1 chữ số).\nSắp tuổi cao nhất trước, lấy 5 dòng.",
		"starter": "SELECT relname, relfrozenxid FROM pg_class;",
		"hints": [
			"age(c.relfrozenxid) cho số transaction đã trôi từ mốc freeze. Lọc bảng thường và materialized view bằng c.relkind IN ('r', 'm').",
			"round(100.0 * age(c.relfrozenxid) / current_setting('autovacuum_freeze_max_age')::int, 1) AS pct_of_max ... ORDER BY xid_age DESC LIMIT 5",
		],
		"solution": "SELECT c.oid::regclass AS tbl,\n\tage(c.relfrozenxid) AS xid_age,\n\tround(100.0 * age(c.relfrozenxid) /\n\t\tcurrent_setting('autovacuum_freeze_max_age')::int, 1) AS pct_of_max\nFROM pg_class c\nWHERE c.relkind IN ('r', 'm')\nORDER BY xid_age DESC\nLIMIT 5;",
		"explain": "Truy vấn này nên nằm trong hệ thống giám sát: pct_of_max cho biết bảng nào sắp bị autovacuum chống wraparound ép chạy. Đọc autovacuum_freeze_max_age qua current_setting thay vì gõ cứng 200 triệu để đúng với cụm bị chỉnh. Phiên bản đầy đủ nên gộp cả bảng TOAST (greatest với age của reltoastrelid) vì chúng cũng có relfrozenxid riêng.",
		"checks": {
			"must": [
				["FROM\\s+pg_class", "đọc từ pg_class"],
				["age\\s*\\(\\s*(c\\.)?relfrozenxid\\s*\\)", "age(relfrozenxid)"],
				["relkind\\s+IN\\s*\\(\\s*'r'\\s*,\\s*'m'\\s*\\)", "lọc relkind IN ('r', 'm')"],
				["current_setting\\s*\\(\\s*'autovacuum_freeze_max_age'\\s*\\)", "so với current_setting('autovacuum_freeze_max_age')"],
				["ORDER\\s+BY\\s+(xid_age|age\\s*\\([^)]*\\))\\s+DESC", "ORDER BY tuổi giảm dần"],
				["LIMIT\\s+5\\b", "LIMIT 5"],
			],
			"forbid": [],
		},
	},
	{
		"id": "lb_pg_sync_quorum_config",
		"topic": "Scale, Replication & HA",
		"level": "adv",
		"title": "Sync replication chịu được mất 1 standby: ANY 1",
		"task": "Cụm có hai standby s1, s2. Hiện synchronous_standby_names = 's1' nên s1 reboot là mọi ghi treo.\nĐặt lại bằng ALTER SYSTEM để commit chỉ cần MỘT trong hai standby xác nhận (quorum), rồi nạp lại cấu hình mà không restart.",
		"starter": "ALTER SYSTEM SET synchronous_standby_names = 's1';\nSELECT pg_reload_conf();",
		"hints": [
			"Cú pháp quorum: 'ANY num_sync (tên1, tên2)'.",
			"ALTER SYSTEM SET synchronous_standby_names = 'ANY 1 (s1, s2)'; rồi SELECT pg_reload_conf();",
		],
		"solution": "ALTER SYSTEM SET synchronous_standby_names = 'ANY 1 (s1, s2)';\nSELECT pg_reload_conf();",
		"explain": "Chỉ khai một standby đồng bộ thì commit có thể không hoàn tất nếu nó chết. ANY 1 (s1, s2) là quorum: một trong hai trả lời là đủ nên mất 1 node vẫn ghi được mà dữ liệu đã nằm trên ít nhất một standby. FIRST 2 hoặc ANY 2 cần cả hai nên còn kém chịu lỗi hơn. Đổi synchronous_commit sang off/local sẽ bỏ luôn bảo đảm RPO = 0.",
		"checks": {
			"must": [
				["ALTER\\s+SYSTEM\\s+SET\\s+synchronous_standby_names\\s*=\\s*'\\s*ANY\\s+1\\s*\\(\\s*s1\\s*,\\s*s2\\s*\\)\\s*'", "synchronous_standby_names = 'ANY 1 (s1, s2)'"],
				["pg_reload_conf\\s*\\(\\s*\\)", "nạp lại cấu hình bằng pg_reload_conf()"],
			],
			"forbid": [
				["(FIRST|ANY)\\s+2\\b", "cần cả hai standby thì mất 1 node là treo ghi"],
				["synchronous_commit\\s*=\\s*'?(off|local)", "tắt đồng bộ làm mất bảo đảm RPO = 0"],
			],
		},
	},
	{
		"id": "lb_pg_slot_lost_guard",
		"topic": "Scale, Replication & HA",
		"level": "mid",
		"title": "Lưới an toàn slot: giới hạn WAL giữ lại + tìm slot sắp lost",
		"task": "1) Đặt max_slot_wal_keep_size = '50GB' bằng ALTER SYSTEM và nạp lại cấu hình.\n2) Viết truy vấn pg_replication_slots trả slot_name, active, wal_status, safe_wal_size cho slot có wal_status khác 'reserved', sắp safe_wal_size nhỏ nhất trước (NULL, tức lost, lên đầu).",
		"starter": "SELECT * FROM pg_replication_slots;",
		"hints": [
			"max_slot_wal_keep_size mặc định -1 là giữ vô hạn. Đặt một giá trị dương cùng đơn vị để giới hạn.",
			"WHERE wal_status <> 'reserved' ORDER BY safe_wal_size NULLS FIRST.",
		],
		"solution": "ALTER SYSTEM SET max_slot_wal_keep_size = '50GB';\nSELECT pg_reload_conf();\nSELECT slot_name, active, wal_status, safe_wal_size\nFROM pg_replication_slots\nWHERE wal_status <> 'reserved'\nORDER BY safe_wal_size NULLS FIRST;",
		"explain": "Slot không bị giới hạn có thể giữ WAL tới khi đầy đĩa primary. Đặt max_slot_wal_keep_size đổi rủi ro đầy đĩa lấy rủi ro slot tụt quá mức bị lost (standby phải dựng lại). wal_status chuyển reserved, extended, unreserved, lost; safe_wal_size là số byte WAL còn có thể ghi trước khi slot thành lost (NULL khi đã lost hoặc khi giới hạn là -1). Alert ở wal_status khác reserved.",
		"checks": {
			"must": [
				["ALTER\\s+SYSTEM\\s+SET\\s+max_slot_wal_keep_size\\s*=\\s*'\\d+\\s*(GB|MB|TB)'", "đặt max_slot_wal_keep_size có đơn vị dương"],
				["FROM\\s+pg_replication_slots", "đọc từ pg_replication_slots"],
				["wal_status\\s*(<>|!=)\\s*'reserved'|wal_status\\s+NOT\\s+IN", "lọc wal_status khác 'reserved'"],
				["safe_wal_size", "cột safe_wal_size"],
			],
			"forbid": [
				["SELECT\\s+\\*", "SELECT * (chỉ lấy đúng cột cần)"],
				["max_slot_wal_keep_size\\s*=\\s*'?-1", "-1 là giữ WAL không giới hạn"],
			],
		},
	},
	{
		"id": "lb_pg_ch_cdc_checkpoint",
		"topic": "Migration, Ops & Outbox/CDC",
		"level": "adv",
		"title": "Chaos: consumer CDC áp thay đổi + checkpoint LSN không trùng, không mất",
		"task": "Consumer nhận thay đổi {id, lsn, delta} từ slot logical (giao theo thứ tự nhưng at-least-once). Phải cộng delta vào key 'total' và nhớ LSN đã xử lý ở key 'ckpt' để bỏ qua bản giao lại. Kết quả: total = 12, ckpt = 20 dù giao trùng hay crash giữa chừng. Code mồi chỉ cộng rồi ghi ckpt mà chưa dùng ckpt để chặn bản giao lại.",
		"starter": "def handle(msg, db):\n    db.add('total', msg['delta'])\n    db.put('ckpt', msg['lsn'])\n",
		"hints": [
			"Bỏ qua message có msg['lsn'] <= db.get('ckpt', 0). Nhưng nếu crash giữa db.add và db.put('ckpt') thì lần giao lại vẫn thấy ckpt cũ và cộng delta lần hai.",
			"Gói kiểm tra ckpt, cộng delta và ghi ckpt vào cùng một with db.tx():",
		],
		"solution": "def handle(msg, db):\n    with db.tx():\n        if msg['lsn'] <= db.get('ckpt', 0):\n            return\n        db.add('total', msg['delta'])\n        db.put('ckpt', msg['lsn'])\n",
		"explain": "Cần cả hai: (1) kiểm tra ckpt để bỏ qua bản giao lại, (2) hiệu ứng (cộng delta) và checkpoint (đã xử lý tới LSN nào) phải commit nguyên tử. Tách rời thì crash ở giữa tạo ra trạng thái 'đã áp thay đổi nhưng chưa nhớ' và lần giao lại sẽ áp trùng. Đây cũng là lý do consumer CDC tốt lưu offset trong cùng transaction với kết quả (hoặc làm hiệu ứng idempotent).",
		"chaos": {
			"entry": "handle",
			"reorder": False,
			"db": {},
			"messages": [{"id": "c1", "lsn": 10, "delta": 5}, {"id": "c2", "lsn": 20, "delta": 7}],
			"expect": {"total": 12, "ckpt": 20},
		},
	},
	{
		"id": "lb_pg_ch_epoch_fence",
		"topic": "Scale, Replication & HA",
		"level": "adv",
		"title": "Chaos: fencing bằng epoch, ghi muộn từ primary cũ không được thắng",
		"task": "Sau failover, node mới dùng epoch 2, primary cũ (epoch 1) còn có thể gửi ghi đến muộn hoặc sai thứ tự. Message {id, epoch, val}: lưu val vào key 'cfg' và epoch vào key 'epoch'. Một ghi có epoch nhỏ hơn epoch đã thấy phải bị bỏ qua. Cuối cùng cfg = 'new', epoch = 2 dù thứ tự giao thế nào.",
		"starter": "def handle(msg, db):\n    db.put('cfg', msg['val'])\n    db.put('epoch', msg['epoch'])\n",
		"hints": [
			"Ghi 'old' (epoch 1) đến sau ghi 'new' (epoch 2) sẽ ghi đè lên giá trị mới nếu không có kiểm tra.",
			"Đọc epoch hiện tại, chỉ ghi khi msg['epoch'] >= epoch hiện tại; gói trong with db.tx():",
		],
		"solution": "def handle(msg, db):\n    with db.tx():\n        if msg['epoch'] >= db.get('epoch', 0):\n            db.put('cfg', msg['val'])\n            db.put('epoch', msg['epoch'])\n",
		"explain": "Fencing token (epoch/term) là cách chặn primary cũ 'sống lại': mọi ghi mang epoch và bên nhận từ chối epoch thấp hơn đã thấy, nên ghi muộn từ nhánh cũ không thắng được. Thiếu guard thì thứ tự giao quyết định kết quả (last write wins), đúng kịch bản split brain. Đặt kiểm tra và ghi trong cùng transaction để crash không để lại trạng thái nửa vời.",
		"chaos": {
			"entry": "handle",
			"reorder": True,
			"db": {},
			"messages": [{"id": "w1", "epoch": 1, "val": "old"}, {"id": "w2", "epoch": 2, "val": "new"}],
			"expect": {"cfg": "new", "epoch": 2},
		},
	},
]
