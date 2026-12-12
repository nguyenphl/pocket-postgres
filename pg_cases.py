"""Bài dài (case study) bổ sung — nối vào SPEC["deeps"]. Schema: pocket-techkit/CONTENT_SCHEMA.md"""

DEEPS = []

DEEPS.append({
	"id": "cs_pg_xmin_horizon_bloat",
	"topic": "MVCC & Vacuum",
	"level": "adv",
	"title": "Case Study: Bảng bloat dù autovacuum chạy liên tục — xmin horizon bị giữ",
	"sections": [
		["1. Bối cảnh & triệu chứng", """Ví dụ minh hoạ: bảng `orders` của một hệ thống thương mại điện tử, update trạng thái đơn liên tục. Sau vài tuần:
- Kích thước bảng và index phình gấp nhiều lần so với lượng dữ liệu sống.
- Query lẽ ra dùng Index Scan nay chậm dần, `Buffers: shared read` tăng.
- `pg_stat_user_tables.n_dead_tup` ngày càng lớn dù log báo autovacuum vẫn chạy đều đặn.
Đội ops phản xạ: hạ `autovacuum_vacuum_scale_factor`, tăng worker. Không có tác dụng. Đây là dấu hiệu kinh điển: vacuum chạy nhưng không được phép dọn."""],
		["2. Chẩn đoán", """Bước 1: xem bảng nào có nhiều dead tuple và lần vacuum gần nhất.
`SELECT relname, n_live_tup, n_dead_tup, last_autovacuum FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 10;`

Bước 2: chạy `VACUUM (VERBOSE) orders;` và đọc dòng "dead row versions cannot be removed yet, oldest xmin: N". Dòng này nói thẳng có một xmin cũ đang chặn dọn dẹp.

Bước 3: tìm thủ phạm giữ horizon. Có 4 nguồn, phải kiểm tra đủ cả 4:
- Session lâu: `SELECT pid, state, xact_start, age(backend_xmin) FROM pg_stat_activity WHERE backend_xmin IS NOT NULL ORDER BY age(backend_xmin) DESC;`
- Replication slot: `SELECT slot_name, active, xmin, catalog_xmin, age(xmin), age(catalog_xmin) FROM pg_replication_slots;`
- Prepared transaction bị bỏ quên: `SELECT gid, prepared, owner FROM pg_prepared_xacts;`
- Standby có `hot_standby_feedback = on` đang chạy query dài: xmin của standby được báo ngược về primary và hiện ở `backend_xmin` của walsender trong `pg_stat_replication`.

Trong case này: một job báo cáo mở transaction REPEATABLE READ, chạy một query rồi treo ở trạng thái `idle in transaction` suốt 9 giờ, cộng thêm một slot logical không còn consumer."""],
		["3. Nguyên nhân gốc vật lý", """MVCC không ghi đè tại chỗ: UPDATE tạo version tuple mới, version cũ vẫn nằm trong page heap với xmax đã set. VACUUM chỉ được xoá một version cũ khi không còn snapshot nào có thể nhìn thấy nó, tức xmax nhỏ hơn "xmin horizon" (xmin nhỏ nhất của mọi snapshot và transaction đang sống).

Ai giữ horizon:
- Transaction REPEATABLE READ/SERIALIZABLE giữ nguyên một snapshot suốt transaction, dù sau đó chỉ đứng yên.
- Transaction READ COMMITTED chỉ giữ snapshot trong lúc chạy từng câu lệnh, nhưng nếu đã ghi (có xid) thì xid đó vẫn giữ horizon cho tới khi commit/rollback, và nó còn giữ các lock đã lấy.
- Slot có `xmin`/`catalog_xmin` cũ, prepared transaction và feedback từ standby cũng giữ horizon theo cách tương tự.

Hậu quả vật lý:
- Mọi dead tuple sinh ra sau horizon đều không dọn được, page heap đầy rác, bảng phình.
- HOT pruning trong page cũng bị chặn, index tiếp tục phình vì mỗi update không-HOT thêm entry mới.
- Vacuum vẫn tốn I/O để quét rồi bỏ qua: autovacuum trông "đang chạy" nhưng vô ích, còn tăng tải đĩa.
Tăng worker hay hạ scale_factor chỉ khiến vacuum chạy nhiều hơn trên cùng một horizon bị kẹt."""],
		["4. Phương án A/B/C", """A. Giết thủ phạm và đặt timeout (chặn tái diễn).
Nhanh, rẻ. Rủi ro: ngắt giữa chừng một job hợp lệ; cần app biết retry.

B. Tune autovacuum theo bảng nóng (sau khi horizon đã tự do).
`ALTER TABLE orders SET (autovacuum_vacuum_scale_factor = 0.01, autovacuum_vacuum_threshold = 1000, fillfactor = 85);`
Hạ ngưỡng để vacuum kịp bảng lớn, fillfactor thấp giúp HOT update. Trade-off: vacuum thường xuyên hơn tốn I/O; fillfactor thấp tốn dung lượng.

C. Thu hồi dung lượng đã phình: `VACUUM FULL` hoặc `pg_repack`.
`VACUUM FULL` giữ ACCESS EXCLUSIVE lock cả bảng, chặn mọi đọc ghi, thường không chấp nhận được trên bảng nóng. `pg_repack` (extension) làm online bằng bảng bóng + trigger, chỉ khoá ngắn ở đầu/cuối, cần dung lượng trống thêm cỡ một bản sao bảng.

Lưu ý: A là bắt buộc, B là giảm thiểu, C chỉ làm nếu bloat đã quá lớn và không tự dùng lại được. VACUUM thường không trả dung lượng về OS (trừ phần đuôi bảng), chỉ để chỗ trống cho dữ liệu mới."""],
		["5. Cách chọn & vì sao", """Chọn A trước, B ngay sau đó, C có điều kiện.
1. Giải phóng horizon: `SELECT pg_terminate_backend(pid)` cho session idle in transaction quá hạn (xác nhận với chủ job), và `SELECT pg_drop_replication_slot('slot_cu');` cho slot không có consumer. Prepared transaction bị bỏ quên thì `ROLLBACK PREPARED 'gid'`.
2. Đặt rào chắn vĩnh viễn: `ALTER ROLE report_user SET idle_in_transaction_session_timeout = '60s';` và `statement_timeout` hợp lý cho role báo cáo. Từ PG17 có thêm `transaction_timeout` để giới hạn tổng thời gian transaction.
3. Với tải đọc dài cho báo cáo, chuyển sang replica riêng và chọn một trong hai: `max_standby_streaming_delay` cao (replica tụt lại khi có xung đột), hoặc `hot_standby_feedback = off` (query trên replica có thể bị cancel do xung đột recovery). Bật feedback thì lại kéo horizon của primary.
4. Sau khi horizon tự do, chạy `VACUUM (VERBOSE) orders;` thủ công một lần và quan sát dead tuple giảm.

Vì sao không bắt đầu bằng C: dọn bloat khi horizon vẫn bị kẹt chỉ làm bảng phình lại; và repack tạo thêm WAL/IO đúng lúc hệ thống đang yếu."""],
		["6. Rollout, rollback, đo lại", """Rollout: áp timeout cho role trước ở môi trường thử, sau đó prod theo từng role. `ALTER ROLE ... SET` chỉ có hiệu lực với session mới nên không ngắt gì đang chạy.
Rollback: `ALTER ROLE report_user RESET idle_in_transaction_session_timeout;` và `ALTER TABLE orders RESET (autovacuum_vacuum_scale_factor);` đều hồi phục ngay, không cần restart.

Đo lại, đặt thành alert chứ không chỉ kiểm tay:
- Tuổi horizon: `SELECT max(age(backend_xmin)) FROM pg_stat_activity;` và `age(xmin)` của slot; cảnh báo khi vượt ngưỡng của đội.
- `n_dead_tup / (n_live_tup + n_dead_tup)` theo bảng.
- Log: bật `log_autovacuum_min_duration = 0` để thấy số tuple "dead but not yet removable" trong từng lần chạy.
- Ước lượng bloat chính xác bằng `pgstattuple` hoặc `pgstattuple_approx` (extension, tốn I/O với bảng lớn).
Chỉ số thành công: số "dead but not yet removable" về gần 0 và kích thước bảng ổn định qua nhiều chu kỳ vacuum."""],
		["7. Bài học & bẫy phỏng vấn", """- Triệu chứng "vacuum chạy mà bảng vẫn phình" gần như luôn là horizon bị giữ chứ không phải thiếu worker. Câu trả lời Staff phải nêu 4 nguồn: transaction dài, slot, prepared xact, hot_standby_feedback.
- Bẫy: nói "chạy VACUUM FULL cho nhanh" trên bảng nóng. Phải nêu ACCESS EXCLUSIVE và đề xuất pg_repack có kiểm soát.
- Bẫy: tưởng idle in transaction vô hại vì không chạy query. Thực ra nó có thể giữ snapshot/xid và chắc chắn giữ lock đã lấy.
- Đo bằng số: dead tuple, tuổi xmin, kích thước, không đo bằng cảm giác.
- Nêu phiên bản: `idle_in_transaction_session_timeout` từ 9.6; `transaction_timeout` từ PG17."""],
	],
	"diagram": """  Snapshot cũ (idle in tx, slot, standby)
        |  xmin = 1000
        v
  +---------------------------------------+
  | heap page: version cũ  xmax=1500   <--+-- VACUUM hỏi:
  |            version cũ  xmax=2300      |   "còn ai nhìn
  |            version cũ  xmax=9000      |    thấy không?"
  |            version sống               |   Có (xmin 1000
  +---------------------------------------+   < xmax) => GIỮ
  Horizon bị kẹt ở 1000:
    dead tuple mới sinh ra -> không dọn
    => page đầy rác => bảng+index phình
  Gỡ snapshot cũ => horizon nhảy lên => dọn được""",
	"code": """-- 1) Ai đang giữ horizon?
SELECT pid, usename, state, xact_start,
       age(backend_xmin) AS xmin_age
FROM pg_stat_activity
WHERE backend_xmin IS NOT NULL
ORDER BY age(backend_xmin) DESC;

SELECT slot_name, slot_type, active,
       age(xmin) AS xmin_age,
       age(catalog_xmin) AS cat_age
FROM pg_replication_slots;

SELECT gid, prepared FROM pg_prepared_xacts;

-- 2) Chặn tái diễn
ALTER ROLE report_user
  SET idle_in_transaction_session_timeout = '60s';

-- 3) Tune bảng nóng
ALTER TABLE orders SET (
  autovacuum_vacuum_scale_factor = 0.01,
  autovacuum_vacuum_threshold = 1000,
  fillfactor = 85
);

-- 4) Kiểm tra dọn được chưa
VACUUM (VERBOSE) orders;""",
	"qa_q": "Giả sử đã giết hết session cũ và xoá slot, nhưng VACUUM VERBOSE vẫn báo dead row versions cannot be removed yet. Bạn tìm tiếp ở đâu, và vì sao vẫn có thể thấy tình trạng này khi không còn ai mở transaction?",
	"qa_a": "Tôi kiểm tra tiếp 3 chỗ. Một là pg_prepared_xacts: prepared transaction sống qua restart và vẫn giữ xmin. Hai là standby bật hot_standby_feedback: xmin của standby hiện ở backend_xmin của walsender trong pg_stat_replication, nên phải tìm query dài trên standby. Ba là slot: slot physical giữ xmin nếu có feedback, slot logical giữ catalog_xmin. Cũng cần nhớ VACUUM chỉ dọn được tuple có xmax nhỏ hơn horizon, nên vài tuple vừa bị xoá gần đây tạm chưa dọn là bình thường nếu con số không tăng mãi. Tôi theo dõi xu hướng của số tuple dead but not yet removable trong log autovacuum qua nhiều lần chạy chứ không chỉ một lần đo.",
})

DEEPS.append({
	"id": "cs_pg_zero_downtime_300m",
	"topic": "Migration, Ops & Outbox/CDC",
	"level": "adv",
	"title": "Case Study: Migration bảng 300 triệu dòng không downtime",
	"sections": [
		["1. Bối cảnh & yêu cầu", """Ví dụ minh hoạ: bảng `events` khoảng 300 triệu dòng, ghi liên tục cả ngày, có hai thay đổi cần làm:
- Thêm cột `tenant_id bigint NOT NULL` có giá trị suy ra từ bảng `accounts`.
- Thêm index để phục vụ truy vấn mới theo `(tenant_id, created_at)`.
Ràng buộc: không cửa sổ bảo trì, không làm API timeout, replica không được lag quá vài giây, phải rollback được ở mọi bước.
Cách ngây thơ `ALTER TABLE ... ADD COLUMN ... NOT NULL` rồi `UPDATE events SET tenant_id = ...` trong một câu sẽ giữ lock, sinh WAL khổng lồ và bloat gấp đôi bảng."""],
		["2. Vì sao ngây thơ thất bại", """Cơ chế vật lý cần nắm trước khi chọn cách làm:
- Hầu hết `ALTER TABLE` cần ACCESS EXCLUSIVE lock. Quan trọng hơn: lock request xếp hàng. Nếu có một transaction dài đang đọc bảng, lệnh ALTER chờ, và mọi query sau đó cũng xếp hàng sau ALTER. Chỉ một ALTER chờ lock cũng đủ đánh sập API.
- Từ PG11, `ADD COLUMN ... DEFAULT <hằng số>` là thay đổi metadata, không rewrite bảng. Default volatile (ví dụ `random()`) vẫn rewrite. Ở case này giá trị cần tính theo từng dòng nên vẫn phải backfill.
- `UPDATE` một phát 300 triệu dòng tạo 300 triệu tuple mới: bảng phình gấp đôi, WAL khổng lồ làm replica lag, giữ transaction rất lâu nên kéo xmin horizon, và nếu lỗi thì rollback toàn bộ.
- `SET NOT NULL` trực tiếp phải quét toàn bảng dưới ACCESS EXCLUSIVE.
- `CREATE INDEX` thường chặn ghi suốt thời gian build."""],
		["3. Phương án A/B/C", """A. Expand/Contract trong chính bảng (đề xuất).
Thêm cột nullable, backfill theo batch, thêm ràng buộc NOT NULL qua đường không quét dưới lock nặng, tạo index CONCURRENTLY, rồi đổi code sang cột mới.
Ưu: không downtime, rollback từng bước. Nhược: nhiều bước, cần kỷ luật deploy.

B. Bảng mới + dual write + swap.
Tạo `events_v2`, trigger/app ghi cả hai, copy dữ liệu cũ, đổi tên bằng một transaction ngắn.
Ưu: sạch, đổi được kiểu cột hoặc cách partition. Nhược: cần dung lượng gấp đôi, phải xử lý FK/sequence/quyền, rủi ro lệch dữ liệu.

C. Logical replication sang cluster mới (hoặc công cụ rewrite online như pg_repack).
Ưu: gần như không chạm bảng gốc, hợp khi đổi major version hoặc cấu trúc lớn. Nhược: thêm vận hành, độ phức tạp cao, cutover cần kế hoạch riêng.

Chọn A cho thay đổi cột + index; B dành cho đổi kiểu dữ liệu (vd `int` sang `bigint`) vì rewrite bắt buộc."""],
		["4. Các bước của phương án A", """Bước 0 — đặt rào an toàn cho phiên migration: `SET lock_timeout = '3s'; SET statement_timeout = '15min';` Lệnh DDL nào không lấy được lock trong 3 giây sẽ lỗi thay vì chặn hàng đợi; bọc trong vòng retry có backoff.

Bước 1 — expand: `ALTER TABLE events ADD COLUMN tenant_id bigint;` (nullable, metadata-only, khoá cực ngắn).

Bước 2 — app ghi cột mới cho dòng mới (hoặc trigger `BEFORE INSERT` gán tenant_id), để backlog không tăng thêm.

Bước 3 — backfill theo batch theo khoá chính, mỗi batch một transaction riêng:
`UPDATE events e SET tenant_id = a.tenant_id FROM accounts a WHERE a.id = e.account_id AND e.id > $last AND e.id <= $last + 5000 AND e.tenant_id IS NULL;`
Batch nhỏ giữ lock ngắn, cho autovacuum kịp, và giám sát `pg_stat_replication.replay_lag`; nếu lag vượt ngưỡng thì dừng rồi sleep. Script phải resume được từ `$last`.

Bước 4 — NOT NULL an toàn: `ALTER TABLE events ADD CONSTRAINT events_tenant_nn CHECK (tenant_id IS NOT NULL) NOT VALID;` rồi `ALTER TABLE events VALIDATE CONSTRAINT events_tenant_nn;` (chỉ SHARE UPDATE EXCLUSIVE, không chặn ghi). Từ PG12, `ALTER TABLE events ALTER COLUMN tenant_id SET NOT NULL;` nhận ra check đã validate nên bỏ qua quét; sau đó drop check thừa.

Bước 5 — index: `CREATE INDEX CONCURRENTLY events_tenant_created_idx ON events (tenant_id, created_at);` Không chạy trong transaction block, build chậm hơn (quét 2 lần), nếu thất bại để lại index INVALID."""],
		["5. Bẫy vận hành khi chạy thật", """- CREATE INDEX CONCURRENTLY có thể fail (deadlock, vi phạm unique, bị cancel) và để lại index `indisvalid = false`: vẫn bị cập nhật khi ghi nhưng planner bỏ qua. Kiểm tra: `SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;` rồi `DROP INDEX CONCURRENTLY` và tạo lại.
- Transaction dài của đội khác chặn bước chờ của CONCURRENTLY (nó phải đợi các transaction cũ kết thúc). Kiểm tra `pg_stat_activity` trước khi chạy.
- Foreign key mới: `ADD CONSTRAINT ... FOREIGN KEY ... NOT VALID` rồi `VALIDATE CONSTRAINT`, theo cùng mô thức.
- Unique mới: tạo `UNIQUE INDEX CONCURRENTLY` trước rồi `ADD CONSTRAINT ... UNIQUE USING INDEX`.
- Đổi tên cột/bảng là thay đổi ngắn về lock nhưng phá code cũ đang chạy; chỉ làm khi mọi phiên bản app đã đọc tên mới (expand/contract thật sự).
- Contract (xoá cột cũ) làm sau cùng, sau một chu kỳ phát hành, vì `DROP COLUMN` không hoàn nguyên được từ phía code."""],
		["6. Rollout, rollback, đo lại", """Rollback theo từng bước:
- Sau bước 1 chỉ cần `DROP COLUMN` (cột trống).
- Trong lúc backfill: dừng script là đủ, dữ liệu đã backfill vô hại.
- Sau bước 4: `ALTER TABLE events ALTER COLUMN tenant_id DROP NOT NULL;`.
- Index: `DROP INDEX CONCURRENTLY`.
Chỉ khi đã chuyển hết code sang cột mới và chờ đủ lâu mới làm bước contract.

Đo lại:
- Trước khi bắt đầu: kích thước bảng (`pg_total_relation_size`), tốc độ ghi, replay_lag nền.
- Trong khi chạy: tốc độ batch, `pg_stat_progress_create_index` (cho index), `pg_locks` với `granted = false`, độ trễ API p95/p99.
- Sau khi xong: `EXPLAIN (ANALYZE, BUFFERS)` truy vấn mục tiêu thấy dùng index mới, và dead tuple do backfill đã được autovacuum dọn.
Backfill nên chạy giờ thấp tải, có nút dừng, và có kill-switch dựa trên lag."""],
		["7. Bài học & bẫy phỏng vấn", """- Câu hỏi "ALTER TABLE có an toàn không?" thật ra hỏi về lock level và hàng đợi lock. Hãy nói được: ACCESS EXCLUSIVE, lock queue chặn mọi query sau, và `lock_timeout` + retry.
- Từ PG11 ADD COLUMN với default hằng không rewrite; từ PG12 SET NOT NULL tận dụng check đã VALIDATE. Nêu phiên bản.
- Backfill phải batch, resume được, throttle theo replica lag, không giữ transaction dài.
- CONCURRENTLY không miễn phí: chậm hơn, có thể để lại index INVALID.
- Đổi kiểu cột là trường hợp phải dùng cột/bảng mới vì có rewrite.
- Staff nhấn mạnh quy trình: mọi migration có kế hoạch rollback, chạy lại được (idempotent) và tách rời deploy code."""],
	],
	"diagram": """ app v1        app v2          app v3
   |             |               |
   |  EXPAND     |   MIGRATE     |  CONTRACT
   v             v               v
 +--------+  +----------+   +----------+
 |ADD COL |->| backfill |-->| NOT NULL |
 |nullable|  | batch 5k |   | via CHECK|
 +--------+  +----------+   | NOT VALID|
                 |          +----------+
                 v               |
        giám sát replay_lag      v
        lock_timeout + retry   CREATE INDEX
                               CONCURRENTLY
 Mỗi bước: lock ngắn, rollback được độc lập""",
	"code": """SET lock_timeout = '3s';
SET statement_timeout = '15min';

-- Expand
ALTER TABLE events ADD COLUMN tenant_id bigint;

-- Backfill (lặp trong script, mỗi lần 1 transaction)
UPDATE events e
SET tenant_id = a.tenant_id
FROM accounts a
WHERE a.id = e.account_id
  AND e.id > 0 AND e.id <= 5000
  AND e.tenant_id IS NULL;

-- NOT NULL không quét dưới lock nặng
ALTER TABLE events
  ADD CONSTRAINT events_tenant_nn
  CHECK (tenant_id IS NOT NULL) NOT VALID;
ALTER TABLE events VALIDATE CONSTRAINT events_tenant_nn;
ALTER TABLE events ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE events DROP CONSTRAINT events_tenant_nn;

-- Index (chạy ngoài transaction block)
CREATE INDEX CONCURRENTLY events_tenant_created_idx
  ON events (tenant_id, created_at);

SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;""",
	"qa_q": "Bạn chạy ALTER TABLE ADD COLUMN trên bảng nóng, lock_timeout 3s, nhưng vẫn thấy API timeout hàng loạt trong vài giây. Giải thích cơ chế và cách bạn sửa quy trình.",
	"qa_a": "Cơ chế là hàng đợi lock. ALTER cần ACCESS EXCLUSIVE nên phải chờ mọi transaction đang giữ lock trên bảng. Trong lúc nó chờ, mọi query mới (kể cả SELECT) xếp hàng sau nó vì lock mode xung đột, nên chỉ một transaction dài cũng đủ chặn cả bảng tối đa bằng lock_timeout, ở đây là 3 giây. Cách sửa: dùng lock_timeout rất ngắn như 1 đến 2 giây và vòng retry có backoff và jitter, để mỗi lần thử chặn tối thiểu. Trước khi chạy, kiểm tra pg_stat_activity tìm transaction dài trên bảng và chạy lúc ít tải. Ngoài ra tách thay đổi lớn thành các lệnh cực ngắn: ADD COLUMN nullable chỉ đổi catalog. Không bao giờ để ALTER chờ lock không giới hạn. Retry vô hạn cũng gây vấn đề khác nên đặt trần số lần thử và báo động.",
})

DEEPS.append({
	"id": "cs_pg_outbox_slot_wal_full",
	"topic": "Migration, Ops & Outbox/CDC",
	"level": "adv",
	"title": "Case Study: Outbox + Debezium làm đầy ổ đĩa vì replication slot",
	"sections": [
		["1. Bối cảnh & triệu chứng", """Ví dụ minh hoạ: dịch vụ Order dùng Outbox pattern. Trong cùng một transaction nghiệp vụ, app INSERT dòng vào bảng `outbox`; Debezium (Kafka Connect) đọc WAL qua logical replication slot và đẩy sự kiện lên Kafka. Hệ thống chạy ổn vài tháng, rồi lúc 3 giờ sáng:
- Cảnh báo ổ đĩa của primary vượt 90% rồi 100%; thư mục `pg_wal` chiếm gần hết ổ.
- Primary sập: không ghi được WAL mới, mọi ghi dừng.
Trong khi bảng dữ liệu không to hơn bình thường. Điều bất thường duy nhất: connector Debezium đã dừng từ chiều hôm trước sau một lần deploy Kafka Connect, nhưng slot vẫn còn trên primary."""],
		["2. Chẩn đoán", """Đọc slot trước, đừng đoán:
`SELECT slot_name, plugin, active, restart_lsn, confirmed_flush_lsn, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained FROM pg_replication_slots;`
Thấy `active = f` và `retained` hàng trăm GB: đây là thủ phạm. Với PG13+ có thêm `wal_status` (reserved, extended, unreserved, lost) và `safe_wal_size` để biết còn bao nhiêu trước khi slot bị vô hiệu (khi đã đặt `max_slot_wal_keep_size`).

Khi chưa sập, xem thêm:
- `pg_stat_replication` cho slot đang active: `sent_lsn`, `flush_lsn` cho thấy consumer chậm bao nhiêu.
- `SELECT count(*), pg_size_pretty(sum(size)) FROM pg_ls_waldir();` để thấy dung lượng WAL đang bị giữ.
- Log Kafka Connect để biết connector chết vì lý do gì.
- `pg_stat_archiver`: nếu WAL archiving cũng lỗi thì WAL còn bị giữ bởi `archive_command` thất bại, một nguyên nhân riêng cần loại trừ."""],
		["3. Nguyên nhân gốc vật lý", """Logical replication slot là một cam kết của primary: "tôi sẽ giữ mọi WAL từ restart_lsn trở đi cho tới khi consumer xác nhận". Postgres không tự hiểu consumer đã chết; mặc định nó giữ vô hạn. WAL không được tái sử dụng/xoá ở checkpoint nên `pg_wal` phình tới khi hết ổ.

Có thêm một cơ chế phụ: slot logical giữ `catalog_xmin`, chặn vacuum dọn catalog hệ thống nên bloat catalog đi kèm.

Một bẫy khác ngay cả khi connector đang chạy: slot chỉ tiến (confirmed_flush_lsn) khi consumer xác nhận. Nếu database chỉ có rất ít thay đổi thuộc bảng được publish trong khi cluster ghi nhiều ở chỗ khác, vị trí xác nhận dễ đứng yên lâu và WAL tích tụ. Cách giảm: heartbeat của Debezium (`heartbeat.interval.ms`, kèm `heartbeat.action.query` ghi một dòng nhỏ vào bảng heartbeat để có sự kiện trong WAL của chính database đó)."""],
		["4. Phương án A/B/C", """A. Cứu hoả: nếu consumer không còn cần slot (hoặc chấp nhận snapshot lại) thì `SELECT pg_drop_replication_slot('debezium_orders');` — WAL được giải phóng ở checkpoint tiếp theo. Cái giá: connector mất vị trí và phải snapshot lại; chỉ làm khi đã xác nhận với chủ connector. Nếu primary đã đầy và không khởi động được, cần thêm dung lượng đĩa trước (mở rộng volume), tuyệt đối không xoá tay file trong `pg_wal`.

B. Đặt trần: `max_slot_wal_keep_size` (PG13+). Khi slot vượt trần, Postgres vô hiệu hoá slot (wal_status = lost) để bảo vệ primary. Đổi lại consumer mất vị trí và phải resync. Primary an toàn hơn consumer; đây là quyết định kinh doanh cần thống nhất.

C. Giám sát chủ động + heartbeat + vận hành connector HA: cảnh báo khi `retained` vượt ngưỡng, connector có healthcheck và tự khởi động lại, runbook resync. Với failover của chính primary, slot logical không tự có trên standby ở các bản cũ; PG17 bổ sung cơ chế đồng bộ slot (cờ `failover` khi tạo slot, `sync_replication_slots` trên standby) — cần kiểm tra tài liệu đúng bản bạn dùng.

Cách kết hợp: B làm lưới an toàn, C làm cảnh báo sớm, A là thao tác sự cố."""],
		["5. Cách chọn & vì sao", """Chọn B + C, kèm A như runbook.
Lý do: A một mình không ngăn tái diễn; C một mình phụ thuộc người phản ứng kịp; B bảo đảm primary sống sót ngay cả khi mọi thứ khác lỡ. Chấp nhận trade-off consumer mất slot là chọn đúng vì ta cần Outbox đủ bền chứ không cần giữ vị trí vô hạn.

Nhờ pattern Outbox, mất slot không mất sự kiện: dòng outbox vẫn nằm trong bảng. Khi cần resync, cho connector snapshot lại, hoặc dùng relay polling dự phòng đọc bảng `outbox` chưa phát (cột `published_at IS NULL`). Do đó consumer phải idempotent (khoá `event_id`) vì sẽ có phát lại.

Ghi chú thiết kế outbox: với Debezium đọc từ WAL, có thể xoá dòng outbox ngay sau khi chèn trong cùng transaction (WAL vẫn ghi lại INSERT) để bảng không phình; hoặc dùng `pg_logical_emit_message` (PG14+) để không cần bảng outbox thực. Nếu dùng relay polling thì không xoá ngay mà đánh dấu đã phát rồi dọn định kỳ."""],
		["6. Rollout, rollback, đo lại", """Rollout:
1. Thêm giám sát trước tiên: truy vấn `retained` ở mục 2 đẩy vào hệ thống metric; cảnh báo khi WAL bị giữ vượt một tỉ lệ đã chọn của dung lượng đĩa dành cho WAL.
2. Đặt `max_slot_wal_keep_size` nhỏ hơn dung lượng đĩa còn trống trừ phần dự phòng, tính từ tốc độ sinh WAL ở giờ cao điểm (đo, đừng đoán). Tham số này có hiệu lực khi reload cấu hình.
3. Bật heartbeat cho connector.
4. Diễn tập: dừng connector trên môi trường thử, quan sát `retained` tăng, cảnh báo nổ, wal_status đổi trạng thái; thử quy trình resync.

Rollback: `ALTER SYSTEM RESET max_slot_wal_keep_size;` rồi reload trả về mặc định -1 (không giới hạn) — đừng làm với đĩa nhỏ. Heartbeat tắt bằng cấu hình connector.

Đo lại: `retained` ổn định thấp khi connector chạy, `confirmed_flush_lsn` tiến đều, độ trễ end-to-end từ commit tới Kafka (đo bằng timestamp trong event)."""],
		["7. Bài học & bẫy phỏng vấn", """- Slot không dùng là bom hẹn giờ. Mọi slot phải có owner, cảnh báo và runbook.
- Phân biệt: slot giữ WAL (restart_lsn) và giữ catalog (catalog_xmin); nêu cả hai.
- Bẫy: "xoá bớt file trong pg_wal cho nhẹ" — cấm; có thể làm hỏng cluster. Dùng `pg_drop_replication_slot`.
- Outbox bảo đảm at-least-once, không phải exactly-once: consumer phải idempotent.
- Với failover: slot logical không tự theo sang standby mới ở các bản cũ; PG17 hỗ trợ đồng bộ slot (cờ failover). Nếu không chắc phiên bản, nói rõ là cần kiểm tra.
- Trả lời Staff: không chỉ sửa sự cố, mà nêu giám sát, trần an toàn, diễn tập và quyết định đánh đổi giữa primary sống và consumer mất vị trí."""],
	],
	"diagram": """  App --txn--> [orders]+[outbox]  (cùng transaction)
                     |
                     v  WAL
        +------------------------------+
        | pg_wal: ...|====giữ====|mới  |
        +------------------------------+
              ^
        restart_lsn của slot
              ^
     [Debezium] --đọc/xác nhận--> Kafka
        (chết) X  => restart_lsn đứng yên
                  => pg_wal phình => đầy ổ => sập
 Lưới an toàn: max_slot_wal_keep_size (PG13+)
 Cảnh báo: pg_wal_lsn_diff(current, restart_lsn)""",
	"code": """-- WAL bị slot giữ
SELECT slot_name, active, wal_status,
       pg_size_pretty(
         pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)
       ) AS retained
FROM pg_replication_slots;

-- Lưới an toàn (rồi reload)
ALTER SYSTEM SET max_slot_wal_keep_size = '50GB';
SELECT pg_reload_conf();

-- Chỉ khi chủ connector xác nhận không cần nữa
SELECT pg_drop_replication_slot('debezium_orders');

-- Outbox: ghi cùng transaction nghiệp vụ
BEGIN;
INSERT INTO orders (id, status) VALUES (42, 'PAID');
INSERT INTO outbox (event_id, aggregate_id, type, payload)
VALUES (gen_random_uuid(), 42, 'OrderPaid', '{"id":42}');
COMMIT;""",
	"qa_q": "Bạn đặt max_slot_wal_keep_size = 50GB và đêm đó connector chết 6 tiếng, slot bị vô hiệu hoá (lost). Business hỏi có mất sự kiện đơn hàng không? Bạn trả lời và khôi phục thế nào?",
	"qa_a": "Với Outbox thì không mất dữ liệu nguồn: mọi sự kiện đã commit vẫn nằm trong bảng outbox, chỉ có đường vận chuyển qua WAL bị đứt. Khôi phục: tạo lại slot và cho connector chạy lại, hoặc dùng relay phụ polling bảng outbox với điều kiện chưa phát để bù khoảng hở, rồi đối soát bằng event_id. Vì sẽ phát lại một số sự kiện nên consumer phải idempotent theo event_id hoặc version. Tôi nói rõ với business là bảo đảm là at-least-once, độ trễ tăng trong sự cố nhưng không mất đơn. Nếu chỉ CDC trực tiếp bảng nghiệp vụ mà không có Outbox thì khoảng sự kiện giữa hai slot phải snapshot lại, tốn kém hơn. Sau sự cố tôi thêm cảnh báo sớm ở ngưỡng thấp hơn trần, và diễn tập quy trình resync định kỳ.",
})

DEEPS.append({
	"id": "cs_pg_saas_multitenant_rls",
	"topic": "Schema, Constraint & Types",
	"level": "adv",
	"title": "Case Study: SaaS multi-tenant — RLS, schema-per-tenant, partition và noisy neighbor",
	"sections": [
		["1. Bối cảnh & bài toán", """Ví dụ minh hoạ: nền tảng SaaS B2B có hàng nghìn tenant, phân bố rất lệch: vài tenant lớn chiếm phần lớn dữ liệu và tải, đuôi dài tenant nhỏ. Yêu cầu:
- Cô lập dữ liệu: lỗi `WHERE` thiếu `tenant_id` không được rò dữ liệu giữa khách hàng (rủi ro pháp lý).
- Một tenant chạy báo cáo nặng không được làm chậm tenant khác (noisy neighbor).
- Chi phí vận hành thấp, migration schema chạy được cho mọi tenant.
- Một số khách doanh nghiệp đòi cô lập mạnh hơn, hoặc xoá/xuất toàn bộ dữ liệu của họ."""],
		["2. Triệu chứng khi làm sai", """Đã gặp ở nhiều hệ thống:
- Dev quên `WHERE tenant_id = ?` ở một endpoint nội bộ: rò dữ liệu chéo tenant.
- Một tenant chạy export hàng chục triệu dòng, `shared_buffers` bị đẩy dữ liệu của tenant khác ra, p99 của mọi tenant tăng.
- Index `(created_at)` không có `tenant_id` dẫn đầu nên truy vấn theo tenant quét nhiều dòng của tenant khác.
- Với schema-per-tenant: hàng chục nghìn schema làm `pg_dump`, migration và `pg_catalog` chậm; mỗi migration phải lặp N lần và có thể lỗi dở dang giữa chừng.
Chẩn đoán dùng: `pg_stat_statements` (nhóm theo `queryid`; nếu app gắn `application_name` theo tầng khách thì lọc được theo tầng), `pg_stat_activity` xem ai chiếm session, `EXPLAIN (ANALYZE, BUFFERS)` để thấy truy vấn quét dòng ngoài tenant."""],
		["3. Phương án A/B/C/D", """A. Shared tables + cột tenant_id + RLS.
`ALTER TABLE invoices ENABLE ROW LEVEL SECURITY; CREATE POLICY tenant_isolation ON invoices USING (tenant_id = current_setting('app.tenant_id')::bigint);`
Ưu: một schema, migration một lần, chi phí thấp, scale tốt theo số tenant. Nhược: cô lập chỉ ở mức logic; noisy neighbor dùng chung tài nguyên; cần kỷ luật: khoá chính/index mọi bảng bắt đầu từ `tenant_id`.

B. Schema-per-tenant (`SET search_path`).
Ưu: xoá/xuất theo tenant dễ (`DROP SCHEMA`/`pg_dump -n`), phân quyền theo schema. Nhược: số lượng đối tượng catalog tăng tuyến tính, migration lặp N lần, pooler với search_path phức tạp, khó phân tích chéo tenant.

C. Partition theo tenant (LIST/HASH).
Ưu: prune partition, tenant lớn có partition riêng với cấu hình vacuum riêng, `DETACH PARTITION` để lưu trữ. Nhược: số partition lớn làm tăng chi phí lập kế hoạch; ràng buộc unique phải gồm khoá partition; không giải quyết cô lập logic.

D. Database/cluster riêng cho tenant lớn (cell-based / sharding).
Ưu: cô lập tài nguyên thật sự, dễ đáp ứng yêu cầu compliance. Nhược: chi phí và vận hành cao, cần lớp định tuyến tenant -> cell."""],
		["4. Cách chọn: hybrid theo kích cỡ tenant", """Chọn A làm mặc định cho đuôi dài, cộng D cho tenant lớn/enterprise (một database hoặc cluster riêng), và có thể C cho riêng vài bảng cực lớn. Lý do: phân bố lệch — tối ưu cho tenant điển hình bằng chi phí thấp, còn tenant ngoại cỡ thì "tách khỏi hồ bơi".

Chi tiết RLS cần làm đúng:
- Mọi bảng tenant-scoped có `tenant_id NOT NULL`, khoá chính `(tenant_id, id)`, mọi index quan trọng bắt đầu `tenant_id`, FK kèm `tenant_id` để không trỏ chéo tenant.
- Role app không phải owner và không có `BYPASSRLS`; superuser và role có BYPASSRLS bỏ qua RLS, owner của bảng cũng bỏ qua mặc định nên dùng `ALTER TABLE ... FORCE ROW LEVEL SECURITY` nếu owner cũng chạy truy vấn.
- Truyền tenant qua session variable trong transaction: `SELECT set_config('app.tenant_id', '42', true);` (tham số cuối true = chỉ trong transaction, tương đương `SET LOCAL`). Điều này bắt buộc khi dùng PgBouncer transaction pooling, vì `SET` cấp session sẽ rò sang client khác dùng chung kết nối.
- `current_setting('app.tenant_id')` không có `missing_ok`: thiếu giá trị thì lỗi, đó là hành vi an toàn (fail closed); đừng dùng `missing_ok` rồi mặc định về một tenant nào đó.
- RLS có chi phí: planner phải thêm điều kiện, hàm không "leakproof" có thể ngăn một số tối ưu; đo bằng EXPLAIN."""],
		["5. Chống noisy neighbor", """Postgres không có quota CPU/IO theo tenant nội bộ, nên dùng nhiều lớp:
- Giới hạn theo role/kết nối: `ALTER ROLE tenant_batch SET statement_timeout = '30s';`, `work_mem`, `idle_in_transaction_session_timeout`; dùng role khác nhau cho OLTP và báo cáo/export.
- Pool riêng theo tầng (tier) trong PgBouncer, `pool_size` riêng và giới hạn kết nối cho tenant lớn, để một tenant không chiếm hết kết nối.
- Đẩy báo cáo nặng sang replica đọc, hoặc xuất dữ liệu qua pipeline thay vì truy vấn trực tiếp.
- Rate limit ở tầng API theo tenant: rẻ nhất, hiệu quả nhất.
- Index và truy vấn tenant-first, phân trang keyset, tránh quét toàn bảng.
- Tenant ngoại cỡ: chuyển sang cell riêng (phương án D). Dữ liệu di chuyển bằng logical replication hoặc backfill + cutover.
Lưu ý: `shared_buffers` và OS cache dùng chung, không cô lập được trong cùng một cluster; chỉ tách cluster mới giải quyết triệt để."""],
		["6. Rollout, rollback, đo lại", """Rollout RLS trên hệ thống đang chạy, từng bảng một:
1. Thêm `tenant_id` + backfill + `NOT NULL` theo mô thức expand/contract (xem case migration).
2. Tạo policy nhưng chưa ENABLE; chạy shadow test: truy vấn thử với role app trên bản sao, so sánh kết quả có và không RLS.
3. ENABLE RLS cho bảng ít rủi ro trước; theo dõi lỗi "unrecognized configuration parameter" (quên set tenant) và p95.
4. Viết test tự động tìm bảng có `tenant_id` mà chưa bật RLS (truy `pg_class.relrowsecurity`) và chạy trong CI.
Rollback: `ALTER TABLE invoices DISABLE ROW LEVEL SECURITY;` tức thì (nhưng chỉ nên khi đã có lớp bảo vệ khác).

Đo lại: p99 theo tenant, chi phí RLS qua `pg_stat_statements` (mean_exec_time trước/sau), số truy vấn vượt `statement_timeout`, tỉ lệ cache hit của tenant lớn."""],
		["7. Bài học & bẫy phỏng vấn", """- Không có đáp án duy nhất: trả lời theo số lượng tenant, độ lệch kích cỡ, yêu cầu compliance và đội vận hành.
- RLS là lưới an toàn, không thay thế kiểm tra ở app; nhưng nó biến lỗi quên WHERE từ sự cố rò rỉ thành lỗi hoặc không có dòng.
- Bẫy: SET session variable với transaction pooling. Phải dùng SET LOCAL/set_config(..., true) trong transaction.
- Bẫy: owner và superuser bỏ qua RLS. Biết FORCE ROW LEVEL SECURITY, BYPASSRLS.
- Bẫy: nghĩ rằng schema-per-tenant luôn tốt hơn; nó khó scale ở số lượng lớn.
- Noisy neighbor chỉ xử lý triệt để bằng tách tài nguyên (pool, replica, cell), mọi thứ còn lại là giảm nhẹ.
- Staff: nêu lối thoát (tenant ngoại cỡ chuyển cell) ngay từ thiết kế, vì dữ liệu mang `tenant_id` sẵn thì di chuyển được."""],
	],
	"diagram": """      Request (tenant=42)
           |
      [API rate limit / tier]
           |
      [PgBouncer pool theo tier]
           |  BEGIN; set_config('app.tenant_id','42',true)
           v
   +--------------------------------+
   |  Cluster chung (tenant nhỏ)    |
   |  invoices(tenant_id, id, ...)  |
   |  RLS: tenant_id = setting      |
   +--------------------------------+
   +--------------+  +--------------+
   | Cell riêng A |  | Cell riêng B |   tenant lớn
   +--------------+  +--------------+
 Router: tenant -> cell (bảng định tuyến)""",
	"code": """CREATE TABLE invoices (
  tenant_id bigint NOT NULL,
  id        bigint GENERATED ALWAYS AS IDENTITY,
  amount    numeric(12,2) NOT NULL,
  PRIMARY KEY (tenant_id, id)
);

ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON invoices
  USING (tenant_id = current_setting('app.tenant_id')::bigint)
  WITH CHECK (tenant_id = current_setting('app.tenant_id')::bigint);

-- Mỗi transaction của app
BEGIN;
SELECT set_config('app.tenant_id', '42', true);
SELECT * FROM invoices WHERE id > 1000 ORDER BY id LIMIT 50;
COMMIT;

-- CI: bảng có tenant_id mà chưa bật RLS
SELECT c.relname
FROM pg_class c
JOIN pg_attribute a ON a.attrelid = c.oid
WHERE a.attname = 'tenant_id' AND c.relkind = 'r'
  AND NOT c.relrowsecurity;""",
	"qa_q": "Dev báo cáo thấy dữ liệu tenant khác một lần duy nhất khi dùng PgBouncer transaction pooling cùng RLS. Bạn nghi điều gì và chặn thế nào?",
	"qa_a": "Tôi nghi session variable bị rò giữa các client dùng chung một server connection: app chạy SET app.tenant_id ở cấp session, kết nối được trả về pool với giá trị cũ, client sau quên set hoặc set sau truy vấn đầu tiên. Cũng có thể có đường đi dùng role owner hoặc BYPASSRLS bỏ qua policy. Cách chặn: luôn đặt giá trị trong transaction bằng set_config với tham số local là true hoặc SET LOCAL, để giá trị tự mất ở cuối transaction. Policy dùng current_setting không có missing_ok để thiếu giá trị thì lỗi (fail closed). Dùng FORCE ROW LEVEL SECURITY và bảo đảm role app không phải owner và không có BYPASSRLS. Thêm test tích hợp chạy hai tenant xen kẽ trên cùng một kết nối. Cuối cùng soát log và pg_stat_statements để xác định phạm vi rò rỉ và báo cáo theo quy trình sự cố.",
})

DEEPS.append({
	"id": "cs_pg_connection_storm_pgbouncer",
	"topic": "Scale, Replication & HA",
	"level": "adv",
	"title": "Case Study: Connection storm — PgBouncer, pool sizing và prepared statement",
	"sections": [
		["1. Bối cảnh & triệu chứng", """Ví dụ minh hoạ: sau đợt marketing, số pod API tăng từ vài chục lên vài trăm. Mỗi pod giữ pool 20 kết nối tới Postgres. Lúc cao điểm:
- Lỗi `FATAL: sorry, too many clients already` và `remaining connection slots are reserved for non-replication superuser connections`.
- CPU của primary cao, load average vọt lên dù QPS không tăng tương xứng; độ trễ p99 tăng dần rồi timeout dây chuyền.
- Đội thử `max_connections` lớn hơn: tạm hết lỗi nhưng hệ thống chậm hơn và đôi khi bị OOM kill."""],
		["2. Chẩn đoán", """Đừng bắt đầu bằng cấu hình, hãy nhìn trạng thái thực:
`SELECT state, wait_event_type, wait_event, count(*) FROM pg_stat_activity WHERE backend_type = 'client backend' GROUP BY 1,2,3 ORDER BY 4 DESC;`
Kết quả điển hình: phần lớn là `idle` (kết nối giữ mà không làm gì), một nhóm `idle in transaction` (app mở transaction rồi gọi API ngoài), và một nhóm `active` chờ `LWLock`/`Lock`/`IO` nhiều.

Xem thêm:
- `SELECT count(*) FROM pg_stat_activity;` so với `SHOW max_connections;`.
- `pg_stat_statements`: tổng `total_exec_time` có tập trung vào vài query? Nếu không, vấn đề là số lượng đồng thời, không phải một truy vấn xấu.
- Memory: mỗi backend là một process riêng, mỗi node plan có thể dùng tới `work_mem`; `htop`/cgroup cho thấy RSS từng backend.
- Nếu đã có PgBouncer: `SHOW POOLS;` xem `cl_waiting`, `sv_active`, `maxwait`; `SHOW STATS;` xem thời gian chờ trung bình."""],
		["3. Nguyên nhân gốc vật lý", """Postgres dùng mô hình một process cho mỗi kết nối. Mỗi kết nối tốn bộ nhớ riêng (cấu trúc phiên, cache catalog), tốn một slot trong ProcArray, và tăng chi phí khi lấy snapshot và tranh chấp lock nội bộ. Số kết nối active vượt số core nhiều lần thì chúng chỉ thay phiên nhau trên CPU và tranh nhau lock/IO, thông lượng không tăng mà độ trễ tăng. Kết nối `idle` không tốn CPU nhiều nhưng chiếm bộ nhớ và slot.

Điều quan trọng: tăng `max_connections` không tăng năng lực xử lý. Nó chỉ cho phép nhiều client chen vào cùng lúc, làm quá tải nặng hơn và giảm bộ nhớ trống cho cache.

Pool phía app nhân với số pod: 300 pod nhân 20 là 6000 kết nối tiềm năng, trong khi một cluster hợp lý thường chỉ cần cỡ vài lần số core kết nối active. Heuristic phổ biến để định cỡ pool là số core cộng với số đĩa nhân hệ số nhỏ, rồi đo; xem đó là điểm xuất phát, không phải chân lý."""],
		["4. Phương án A/B/C", """A. Giảm pool phía app và đặt trần cứng.
Rẻ nhất, nhưng khi nhiều pod thì tổng vẫn lớn; khó kiểm soát khi autoscale.

B. PgBouncer ở chế độ transaction pooling giữa app và Postgres.
Nhiều client (`max_client_conn` lớn) dùng chung ít server connection (`default_pool_size` nhỏ), server connection chỉ được cấp trong lúc một transaction chạy.
Ưu: bảo vệ Postgres, hấp thụ đợt tăng đột biến bằng hàng đợi. Nhược: mất tính năng gắn với session (xem dưới), thêm một thành phần phải HA.

C. Tăng tài nguyên (nhiều core, RAM) hoặc tách read sang replica.
Giúp nếu tải thật sự lớn; không chữa việc phình số kết nối.

Chọn B, kèm A (giảm pool phía app xuống nhỏ vì đã có PgBouncer), và C khi đo thấy thật sự thiếu năng lực."""],
		["5. Chi tiết triển khai B và bẫy tương thích", """Cấu hình tham khảo trong `pgbouncer.ini`: `pool_mode = transaction`, `default_pool_size` theo số core của DB, `max_client_conn` đủ cho tổng client, `reserve_pool_size` và `reserve_pool_timeout` cho đợt đột biến, `query_wait_timeout` để client chờ quá lâu thì thất bại rõ ràng thay vì treo.

Ở transaction pooling, mọi thứ gắn với session không còn đáng tin vì mỗi transaction có thể rơi vào một server connection khác:
- `SET` cấp session, `SET search_path`: dùng `SET LOCAL` trong transaction.
- Advisory lock cấp session (`pg_advisory_lock`): dùng bản `pg_advisory_xact_lock`.
- `LISTEN/NOTIFY`, `WITH HOLD` cursor, bảng tạm sống qua transaction: không dùng được; cần kết nối trực tiếp hoặc session pooling cho những phần này.
- Prepared statement: PgBouncer từ bản 1.21 hỗ trợ prepared statement cấp protocol trong transaction mode thông qua `max_prepared_statements` (đặt khác 0). Với bản cũ hơn, driver phải tắt server-side prepare (ví dụ tham số của driver) nếu không sẽ gặp lỗi kiểu `prepared statement "S_1" does not exist`. Kiểm tra bản PgBouncer và tài liệu driver của bạn.
- `idle in transaction` giờ đắt hơn: nó giữ một server connection của pool, nên đặt `idle_in_transaction_session_timeout` và sửa code gọi API ngoài trong transaction."""],
		["6. Rollout, rollback, đo lại", """Rollout:
1. Dựng PgBouncer (ít nhất hai instance sau load balancer để không tạo single point of failure), cấu hình trên môi trường thử với tải tái hiện.
2. Chuyển một dịch vụ ít rủi ro trước bằng cách đổi host/port trong chuỗi kết nối. Kiểm tra mọi tính năng session ở danh sách trên.
3. Giảm dần pool phía app; tăng dần tỉ lệ dịch vụ đi qua pooler.
Rollback: đổi chuỗi kết nối về trực tiếp (giữ `max_connections` thừa cho phép quay lại, và giữ superuser_reserved_connections để admin vẫn vào được).

Đo lại: `SHOW POOLS` (`cl_waiting` nên về 0 hoặc rất nhỏ khi bình thường), `maxwait`, số backend active ở `pg_stat_activity` xấp xỉ cỡ pool, p99 độ trễ phía app, RSS tổng của Postgres, và số lỗi `too many clients`. Chạy load test có bậc thang (tăng dần số client) để thấy điểm gãy; mục tiêu là thông lượng phẳng và độ trễ tăng có kiểm soát thay vì sập."""],
		["7. Bài học & bẫy phỏng vấn", """- "Tăng max_connections" là phản xạ sai; nêu được lý do: process-per-connection, bộ nhớ, tranh chấp, thông lượng không tăng sau điểm bão hoà.
- Hàng đợi ở pooler có chủ đích: client chờ vài mili giây tốt hơn là mọi người cùng chậm.
- Little's law để định cỡ: số kết nối active cần ≈ thông lượng nhân thời gian phục vụ trung bình của mỗi transaction. Transaction ngắn thì cần ít kết nối.
- Bẫy transaction pooling: SET session, advisory lock session, LISTEN, prepared statement bản PgBouncer cũ.
- Bẫy: PgBouncer đơn lẻ trở thành điểm lỗi duy nhất; phải có HA.
- Staff: gắn timeout ở mọi tầng (app, pooler `query_wait_timeout`, DB `statement_timeout`) và có load shedding để tránh retry storm."""],
	],
	"diagram": """  300 pods x pool 20 = 6000 kết nối?   (trước)
         |
         v
  +--------------------------+
  | PgBouncer (transaction)  |
  |  max_client_conn lớn     |
  |  hàng đợi client chờ     |
  +------------+-------------+
               | default_pool_size nhỏ
               v
  +--------------------------+
  | Postgres: ~ vài chục     |
  | backend active           |
  +--------------------------+
 SHOW POOLS: cl_waiting, sv_active, maxwait
 Mất: SET session, LISTEN, advisory lock session""",
	"code": """-- Ai đang giữ kết nối và làm gì
SELECT state, wait_event_type, wait_event, count(*)
FROM pg_stat_activity
WHERE backend_type = 'client backend'
GROUP BY 1, 2, 3
ORDER BY 4 DESC;

SHOW max_connections;

-- Chặn idle in transaction (đặt theo role app)
ALTER ROLE app_user SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE app_user SET statement_timeout = '15s';

-- Trong transaction pooling: dùng SET LOCAL, không dùng SET
BEGIN;
SET LOCAL search_path = tenant_42, public;
SELECT pg_advisory_xact_lock(42);
COMMIT;

-- pgbouncer.ini (tham khảo)
-- pool_mode = transaction
-- default_pool_size = 20
-- max_client_conn = 3000
-- max_prepared_statements = 100   ; PgBouncer 1.21+
-- query_wait_timeout = 5""",
	"qa_q": "Sau khi đưa PgBouncer vào, một số request ngẫu nhiên báo lỗi 'prepared statement does not exist' và vài job dùng pg_advisory_lock bị chạy trùng. Giải thích và sửa.",
	"qa_a": "Ở transaction pooling, mỗi transaction có thể được cấp một server connection khác, nên mọi trạng thái gắn với session không còn đi theo client. Prepared statement được tạo ở server connection này nhưng câu EXECUTE lại rơi vào connection khác, nên báo không tồn tại. Sửa bằng cách nâng PgBouncer lên bản hỗ trợ prepared statement cấp protocol (1.21 trở lên, đặt max_prepared_statements khác 0) hoặc tắt server-side prepare ở driver. Advisory lock cấp session được giữ trên một server connection và có thể trả về pool với lock còn nguyên, hoặc client sau lại không thấy nó, nên khoá trùng. Đổi sang pg_advisory_xact_lock trong transaction, hoặc dùng kết nối trực tiếp/session pooling riêng cho job cần khoá dài. Tôi cũng rà các dấu hiệu khác như SET session, LISTEN và bảng tạm.",
})

DEEPS.append({
	"id": "cs_pg_replica_lag_failover",
	"topic": "Scale, Replication & HA",
	"level": "adv",
	"title": "Case Study: Replica lag, read-your-writes và failover Patroni",
	"sections": [
		["1. Bối cảnh & triệu chứng", """Ví dụ minh hoạ: ứng dụng có 1 primary và 2 replica streaming; đọc được chia sang replica để giảm tải. Hai vấn đề đồng thời:
- Người dùng cập nhật hồ sơ, tải lại trang vẫn thấy dữ liệu cũ (read-your-writes bị vi phạm). Thỉnh thoảng đơn hàng vừa tạo "không tồn tại" khi trang chi tiết đọc từ replica.
- Trong một lần primary chết, failover xảy ra nhưng đội phát hiện một số giao dịch cuối đã commit trên primary cũ không có trên primary mới, và primary cũ khi sống lại vẫn nhận ghi một lúc (nguy cơ split-brain)."""],
		["2. Chẩn đoán", """Đo lag ở nhiều điểm, vì "lag" có 3 loại: mạng/ghi, flush, và replay.
Trên primary: `SELECT application_name, state, sync_state, sent_lsn, write_lsn, flush_lsn, replay_lsn, write_lag, flush_lag, replay_lag FROM pg_stat_replication;`
Trên standby: `SELECT pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(), now() - pg_last_xact_replay_timestamp() AS replay_delay;` (lưu ý: khi primary yên lặng, replay_delay tăng giả tạo).

Đọc kết quả:
- `sent_lsn` xa `flush_lsn`: mạng hoặc đĩa standby chậm.
- `flush_lsn` xa `replay_lsn`: standby nhận kịp nhưng replay (đơn luồng) không theo kịp, thường do một query đọc dài gây xung đột hoặc I/O replay nặng.
- Xung đột recovery: `SELECT datname, confl_snapshot, confl_lock FROM pg_stat_database_conflicts;` và log "canceling statement due to conflict with recovery".
- Cấu hình liên quan: `max_standby_streaming_delay`, `hot_standby_feedback`."""],
		["3. Nguyên nhân gốc vật lý", """Replication streaming mặc định bất đồng bộ: primary commit xong là trả lời client, WAL gửi đi sau. Standby replay WAL bằng một tiến trình, tuần tự. Hậu quả:
- Có khoảng trễ giữa commit trên primary và thấy được trên replica; khoảng này co giãn theo tải ghi, mạng và xung đột.
- Replay có thể bị chặn bởi truy vấn đọc trên standby cần snapshot cũ: hoặc replay phải chờ (lag tăng, theo `max_standby_streaming_delay`), hoặc truy vấn bị cancel.
- Khi failover, WAL chưa kịp gửi sang standby bị mất: đó là RPO khác 0 của async.

Về split-brain: nếu primary cũ chỉ bị cô lập mạng chứ chưa chết, và hệ thống không có cơ chế bảo đảm nó tự hạ vai, hai node cùng nhận ghi sẽ phân kỳ lịch sử. Phải có fencing: bảo đảm node cũ không thể ghi trước khi node mới được thăng chức."""],
		["4. Phương án cho read-your-writes", """A. Định tuyến theo ngữ cảnh: sau khi người dùng vừa ghi, đọc từ primary trong N giây (cookie hoặc cache theo session), còn lại đọc replica. Đơn giản, hiệu quả; N phải lớn hơn lag thường gặp, nên không chặt chẽ tuyệt đối.

B. Token LSN: sau commit, app lấy `SELECT pg_current_wal_lsn();` (hoặc LSN của chính commit) và đính vào session; khi đọc từ replica, chỉ dùng replica có `pg_last_wal_replay_lsn()` >= token, nếu không thì đọc primary hoặc chờ. Chính xác hơn nhưng cần lớp định tuyến thông minh (proxy/driver) và truy vấn kiểm tra.

C. Đồng bộ: `synchronous_commit = remote_apply` cùng `synchronous_standby_names`. Commit chỉ trả về khi standby đồng bộ đã replay, nên đọc từ standby đó thấy ngay. Đổi lại độ trễ ghi cao hơn và nếu standby đồng bộ chậm/chết thì ghi bị treo (trừ khi cấu hình quorum hoặc cho phép hạ). Các mức khác: `on` (flush trên standby), `remote_write`, `local`, `off`.

Chọn A cho đa số luồng, B cho luồng nhạy cảm; C chỉ cho dữ liệu không được mất (tiền) và chấp nhận độ trễ."""],
		["5. Phương án cho failover an toàn", """Dùng trình điều phối như Patroni với DCS (etcd/Consul) giữ khoá leader có TTL.
- Cấu hình then chốt: `ttl`, `loop_wait`, `retry_timeout`, `maximum_lag_on_failover` (không thăng chức replica tụt quá xa), `use_pg_rewind` để đưa primary cũ về làm replica.
- Fencing: nếu node leader mất liên lạc với DCS, Patroni demote Postgres của nó (tự hạ vai); bật watchdog để node tự khởi động lại nếu tiến trình Patroni treo. Định tuyến client qua HAProxy/VIP với health check theo vai trò (Patroni REST có endpoint kiểm tra primary/replica) để client chỉ thấy một primary.
- Đồng bộ: `synchronous_mode: true` của Patroni giúp chỉ thăng chức replica đã đồng bộ, giảm mất dữ liệu; `synchronous_mode_strict` chặn ghi khi không có standby đồng bộ (ưu tiên không mất dữ liệu hơn tính sẵn sàng).
Trade-off cốt lõi là CAP-ish: async = sẵn sàng cao hơn, có thể mất ít giao dịch cuối; sync strict = không mất, nhưng có thể dừng ghi khi standby sự cố."""],
		["6. Rollout, rollback, đo lại", """Rollout:
1. Đo baseline replay_lag theo giờ trong ít nhất một chu kỳ tải; đặt cảnh báo theo p95 chứ không theo trung bình.
2. Triển khai định tuyến A trước; sau đó thêm token LSN cho luồng cần.
3. Diễn tập failover có kế hoạch (switchover) ngoài giờ, rồi diễn tập failover cưỡng bức (tắt primary, cô lập mạng) ở môi trường thử, kiểm tra: thời gian chuyển, số giao dịch mất (so LSN), primary cũ có bị hạ vai không, client có kết nối lại đúng không.
Rollback: định tuyến về primary bằng một công tắc cấu hình; `synchronous_commit` có thể đặt theo giao dịch/role để rollback không cần restart.

Đo lại: `replay_lag` p95, tỉ lệ đọc trả về dữ liệu cũ (gắn kiểm tra tổng hợp: ghi rồi đọc ngay), RTO đo được trong diễn tập, RPO (số commit mất) bằng đối chiếu LSN."""],
		["7. Bài học & bẫy phỏng vấn", """- Lag có 3 điểm đo (gửi, flush, replay) và có nguyên nhân khác nhau; đừng nói chung chung "replica chậm".
- `hot_standby_feedback` và `max_standby_streaming_delay` là hai cách đổi đánh đổi: bloat primary hoặc lag replica; nêu cả hai.
- Bẫy: tin rằng replica luôn nhất quán với primary. Mặc định là eventual.
- Bẫy: failover tự động không có fencing/watchdog gây split-brain.
- Bẫy: bật synchronous_commit = remote_apply mà chỉ có một standby đồng bộ: standby đó chết thì ghi treo.
- Trả lời Staff: tách yêu cầu theo loại dữ liệu (tiền cần RPO=0, feed không cần), nêu RPO/RTO bằng số đo được từ diễn tập, không từ lý thuyết.
- Chưa xác minh: cơ chế chờ LSN tích hợp sẵn trên standby tuỳ bản; mặc định coi là phải tự poll."""],
	],
	"diagram": """  Client --ghi--> [Primary] --WAL--> [Replica 1] (async)
                     |    \\--WAL--> [Replica 2] (sync)
   WAL vị trí:   sent -> write -> flush -> replay
   pg_stat_replication:  ^lag mạng ^lag đĩa ^lag replay

  Failover (Patroni):
   [etcd: leader key TTL]
        |  mất khoá
        v
   primary cũ: tự demote + watchdog (fencing)
   replica đủ mới nhất -> promote
   primary cũ -> pg_rewind -> làm replica
  Client: HAProxy health check theo vai trò""",
	"code": """-- Primary: lag 3 loại
SELECT application_name, sync_state,
       write_lag, flush_lag, replay_lag,
       pg_wal_lsn_diff(sent_lsn, replay_lsn) AS bytes_behind
FROM pg_stat_replication;

-- Standby: đang ở đâu?
SELECT pg_is_in_recovery(),
       pg_last_wal_receive_lsn(),
       pg_last_wal_replay_lsn(),
       now() - pg_last_xact_replay_timestamp() AS delay;

-- Xung đột recovery
SELECT datname, confl_snapshot, confl_lock, confl_bufferpin
FROM pg_stat_database_conflicts;

-- Token LSN sau commit (app lưu vào session)
SELECT pg_current_wal_lsn();

-- Replica đã đuổi kịp token chưa?
SELECT pg_last_wal_replay_lsn() >= '0/5000000'::pg_lsn AS caught_up;

-- Ghi cần nhất quán mạnh (theo giao dịch)
BEGIN;
SET LOCAL synchronous_commit = remote_apply;
UPDATE wallets SET balance = balance - 100 WHERE id = 7;
COMMIT;""",
	"qa_q": "Bạn chọn synchronous_commit = remote_apply với một standby đồng bộ để đạt read-your-writes. Đêm đó standby đó chết và toàn bộ ghi bị treo. Bạn thiết kế lại thế nào để vừa an toàn dữ liệu vừa không dừng hệ thống?",
	"qa_a": "Sự cố này là hệ quả đánh đổi: một standby đồng bộ duy nhất biến nó thành điểm lỗi cho ghi. Tôi thiết kế lại theo hai hướng. Một là quorum: synchronous_standby_names = ANY 1 (r1, r2, r3) để chỉ cần bất kỳ một trong nhiều standby xác nhận, nên một node chết không chặn ghi. Hai là dùng Patroni synchronous_mode để trình điều phối tự chọn standby đồng bộ khác khi cái hiện tại chết, và tự hạ về async nếu không còn ai, trừ khi bật strict mode vì ưu tiên không mất dữ liệu. Tôi còn giảm phạm vi: chỉ đặt remote_apply theo giao dịch cho luồng cần read-your-writes bằng SET LOCAL, còn lại dùng mức on hoặc local kèm định tuyến đọc theo ngữ cảnh. Cuối cùng cảnh báo khi số standby đồng bộ khoẻ giảm và diễn tập mất một node để đo ảnh hưởng thật.",
})

DEEPS.append({
	"id": "cs_pg_ledger_double_entry",
	"topic": "Transaction, Isolation & Lock",
	"level": "adv",
	"title": "Case Study: Sổ cái thanh toán double-entry — idempotency, lock và Serializable",
	"sections": [
		["1. Bối cảnh & yêu cầu", """Ví dụ minh hoạ: dịch vụ ví nội bộ cho phép chuyển tiền giữa các tài khoản. Yêu cầu cứng:
- Tổng mọi bút toán của một giao dịch phải bằng 0 (ghi nợ = ghi có); không bao giờ có tiền "tự sinh ra".
- Số dư không âm với tài khoản không được thấu chi.
- Client retry (timeout mạng, queue gửi lại) không được trừ tiền hai lần: idempotent theo khoá do client gửi.
- Lịch sử không sửa, không xoá: chỉ thêm bút toán đảo (reversal).
Sự cố đã gặp: hai request chuyển tiền đồng thời từ cùng tài khoản cùng đọc số dư 100 và cùng trừ 80; hoặc retry sinh hai giao dịch; hoặc hai chuyển khoản đảo chiều tạo deadlock."""],
		["2. Chẩn đoán lỗi thường gặp", """- Double spend (lost update): kiểu `SELECT balance` ở app, kiểm tra, rồi `UPDATE accounts SET balance = <giá trị tính ở app>`. Dưới READ COMMITTED, hai transaction đọc cùng 100 và cùng ghi 20.
- Retry sinh hai giao dịch: không có ràng buộc duy nhất theo khoá idempotency, kiểm tra "đã có chưa" rồi mới chèn (race kiểm tra-rồi-ghi).
- Deadlock: A->B và B->A lấy lock hai tài khoản theo thứ tự ngược nhau. Log `deadlock detected` và `pg_locks`/`pg_stat_activity` (`wait_event_type = Lock`) xác nhận.
- Bút toán lệch: bug ghi chỉ một chân. Kiểm tra bằng truy vấn đối soát `SELECT txn_id, sum(amount) FROM ledger_entries GROUP BY txn_id HAVING sum(amount) <> 0;`.
Công cụ: log lỗi SQLSTATE `40P01` (deadlock), `40001` (serialization failure), `23505` (unique violation)."""],
		["3. Mô hình dữ liệu và ràng buộc", """Dùng số nguyên đơn vị nhỏ nhất (`bigint` minor units), tránh float:
- `accounts(id, balance bigint NOT NULL, allow_overdraft bool, CHECK (allow_overdraft OR balance >= 0))`.
- `transfers(id, idempotency_key text NOT NULL UNIQUE, request_hash text, status, created_at)`.
- `ledger_entries(id, transfer_id, account_id, amount bigint NOT NULL CHECK (amount <> 0), created_at)`; quy ước dương là ghi có, âm là ghi nợ.

Bất biến "tổng bằng 0" không biểu diễn được bằng CHECK một dòng. Dùng constraint trigger hoãn đến cuối transaction: `CREATE CONSTRAINT TRIGGER ... AFTER INSERT ON ledger_entries DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION assert_balanced();` hàm kiểm `sum(amount)` theo `transfer_id` bằng 0. Bất biến "không sửa/xoá" đảm bảo bằng `REVOKE UPDATE, DELETE` cho role app và trigger chặn.
Số dư trên `accounts` là bản chiếu để đọc nhanh và để có chỗ khoá; nguồn sự thật là `ledger_entries`, có job đối soát so tổng bút toán với `balance`."""],
		["4. Phương án A/B/C cho đồng thời", """A. Khoá dòng và cập nhật nguyên tử: `UPDATE accounts SET balance = balance - $1 WHERE id = $2 AND balance >= $1` (kiểm số dòng bị ảnh hưởng). Với chuyển khoản, khoá hai tài khoản theo thứ tự id tăng dần để loại deadlock: `SELECT id FROM accounts WHERE id IN ($1,$2) ORDER BY id FOR UPDATE;`.
Ưu: đơn giản, hiệu năng tốt, không cần retry. Nhược: tranh chấp trên tài khoản nóng (ví hệ thống thu phí).

B. Advisory lock cho khoá không có dòng vật lý hoặc phối hợp nhiều bước: `SELECT pg_advisory_xact_lock(hashtext('wallet:' || $1));` tự nhả khi kết thúc transaction. Hữu ích khi cần tuần tự hoá thao tác phức tạp. Nhược: không gắn với dữ liệu, dễ va chạm hash, phải nhất quán thứ tự khoá.

C. Isolation SERIALIZABLE (SSI) và vòng retry.
Ưu: giữ nguyên logic nghiệp vụ "đọc rồi quyết định"; Postgres phát hiện bất thường và huỷ một transaction với `40001`. Nhược: bắt buộc retry toàn bộ transaction với backoff, tốn thêm bộ nhớ predicate lock, tỉ lệ huỷ tăng khi tranh chấp; không thay thế được idempotency.

Chọn A làm mặc định (khoá thứ tự + cập nhật có điều kiện), dùng B/C có chọn lọc cho quy tắc chéo nhiều dòng (ví dụ hạn mức theo ngày trên nhiều tài khoản)."""],
		["5. Idempotency đúng cách", """Thứ tự trong một transaction:
1. `INSERT INTO transfers (idempotency_key, request_hash, status) VALUES ($1,$2,'pending') ON CONFLICT (idempotency_key) DO NOTHING RETURNING id;`
2. Nếu không trả về dòng nào: đã có yêu cầu cùng khoá. Đọc lại dòng cũ: nếu `request_hash` khác thì trả lỗi 409/422 (cùng khoá nhưng nội dung khác, bug phía client); nếu giống và đã xong thì trả lại kết quả cũ.
3. Nếu có: khoá tài khoản theo thứ tự, chèn hai bút toán, cập nhật số dư, đặt `status = 'done'`.
Cơ chế vật lý: unique index là điểm tuần tự hoá. Khi hai transaction cùng chèn một khoá, transaction thứ hai chờ transaction thứ nhất commit hoặc rollback rồi mới biết kết quả; vì vậy không còn race kiểm tra-rồi-ghi. Thêm TTL/dọn dẹp cho bảng khoá sau một khoảng đủ dài so với thời gian retry của client.
Phần ngoài DB (gọi cổng thanh toán bên thứ ba) phải dùng cùng khoá idempotency xuống bên kia, và tách trạng thái pending/done rõ ràng."""],
		["6. Rollout, rollback, đo lại", """Rollout:
1. Thêm unique key và CHECK theo mô thức an toàn (`NOT VALID` rồi `VALIDATE`) trên bảng đang chạy.
2. Chạy job đối soát ở chế độ báo cáo trước, sửa dữ liệu lệch bằng bút toán điều chỉnh (không UPDATE/DELETE).
3. Dịch chuyển luồng ghi sang đường mới dưới feature flag, theo tỉ lệ phần trăm, giám sát lỗi `40P01`/`40001`/`23505`.
Rollback: tắt feature flag; đường cũ vẫn tương thích vì bảng chỉ thêm ràng buộc. Constraint trigger có thể `ALTER TABLE ... DISABLE TRIGGER` trong sự cố nhưng chỉ khi có lớp đối soát bù.

Đo lại: số cặp đối soát lệch (mục tiêu 0), tỉ lệ retry theo mã lỗi, thời gian giữ lock (`pg_stat_activity` với `wait_event_type = 'Lock'`), p99 của endpoint chuyển tiền, và thử nghiệm tải với retry chủ động: gửi cùng một khoá 100 lần song song, kết quả phải đúng một giao dịch."""],
		["7. Bài học & bẫy phỏng vấn", """- Kiểm tra-rồi-ghi ở tầng app luôn có race. Dùng ràng buộc DB và cập nhật nguyên tử có điều kiện.
- Khoá theo thứ tự cố định (ORDER BY id) là cách rẻ nhất loại deadlock; nêu được cả `40P01` và retry cho trường hợp còn sót.
- Serializable không phải thuốc tiên: phải có vòng retry cho cả `40001` và `40P01`, transaction phải đủ ngắn và idempotent.
- Idempotency key cần so cả request_hash để phát hiện tái sử dụng khoá sai.
- Tiền dùng bigint hoặc numeric, không float. Sổ cái chỉ thêm, không sửa; sửa sai bằng bút toán đảo.
- Bẫy: tin `synchronous_commit` hay replica giúp chống double spend; đó là vấn đề đồng thời, không phải nhân bản.
- Staff: nêu bất biến, nơi thực thi (DB vs app), cách đối soát liên tục, và hành vi khi hệ thống ngoài (cổng thanh toán) lỗi giữa chừng."""],
	],
	"diagram": """  Request(key=K, A->B, 80)
        |
        v  BEGIN
  INSERT transfers(key=K) ON CONFLICT DO NOTHING
        |-- trùng? --> trả kết quả cũ (so request_hash)
        v
  SELECT ... WHERE id IN (A,B) ORDER BY id FOR UPDATE
        |        (thứ tự cố định => không deadlock)
        v
  UPDATE accounts SET balance=balance-80
        WHERE id=A AND balance>=80
        v
  INSERT ledger_entries (A,-80), (B,+80)
        v  COMMIT -> deferred trigger: sum = 0
 Lỗi 40001/40P01 => retry cả transaction""",
	"code": """CREATE TABLE transfers (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  idempotency_key text NOT NULL UNIQUE,
  request_hash text NOT NULL,
  status text NOT NULL DEFAULT 'pending'
);

BEGIN;
INSERT INTO transfers (idempotency_key, request_hash)
VALUES ('K-123', 'h1')
ON CONFLICT (idempotency_key) DO NOTHING
RETURNING id;

SELECT id FROM accounts
WHERE id IN (1, 2)
ORDER BY id
FOR UPDATE;

UPDATE accounts SET balance = balance - 80
WHERE id = 1 AND balance >= 80;

UPDATE accounts SET balance = balance + 80 WHERE id = 2;

INSERT INTO ledger_entries (transfer_id, account_id, amount)
VALUES (1, 1, -80), (1, 2, 80);
COMMIT;

-- Đối soát: phải rỗng
SELECT transfer_id, sum(amount)
FROM ledger_entries
GROUP BY transfer_id
HAVING sum(amount) <> 0;""",
	"qa_q": "Interviewer: 'Chạy SERIALIZABLE cho toàn bộ luồng chuyển tiền cho khỏe, khỏi cần khoá thủ công'. Bạn đồng ý không? Điều kiện nào?",
	"qa_a": "Không đồng ý như một giải pháp duy nhất. SERIALIZABLE trong Postgres là SSI: nó phát hiện bất thường và huỷ một transaction bằng lỗi 40001, nên mọi nơi chạy luồng này phải có vòng retry toàn bộ transaction với backoff, và transaction phải ngắn và không có tác dụng phụ ngoài DB, nếu không retry gây trùng. Nó cũng tốn bộ nhớ predicate lock (liên quan max_pred_locks_per_transaction) và khi tranh chấp cao tỉ lệ huỷ tăng. Với trừ tiền, cập nhật nguyên tử có điều kiện cộng khoá theo thứ tự id đơn giản và rẻ hơn, không cần retry cho trường hợp thường. Tôi dùng SERIALIZABLE cho quy tắc chéo nhiều dòng khó diễn đạt bằng ràng buộc, kèm retry. Và dù chọn gì, idempotency key vẫn bắt buộc, vì Serializable không chống trùng do client gửi lại.",
})

DEEPS.append({
	"id": "cs_pg_timeseries_partition_brin",
	"topic": "Index & Query Plan",
	"level": "adv",
	"title": "Case Study: Bảng sự kiện time-series — partition theo thời gian, BRIN và retention",
	"sections": [
		["1. Bối cảnh & triệu chứng", """Ví dụ minh hoạ: bảng `events` ghi log hành vi, chỉ thêm (append-only), hàng trăm triệu dòng và tăng mỗi ngày. Truy vấn chủ yếu theo khoảng thời gian gần đây; dữ liệu cũ hơn 90 ngày phải xoá. Triệu chứng:
- Index B-tree trên `created_at` lớn gần bằng bảng, build và bảo trì chậm, cache không chứa nổi.
- Job xoá hằng đêm `DELETE FROM events WHERE created_at < now() - interval '90 days'` chạy hàng giờ, sinh WAL khổng lồ, replica lag, bảng bloat, autovacuum chạy mãi.
- Truy vấn "7 ngày gần nhất" vẫn chậm dần khi bảng lớn lên."""],
		["2. Chẩn đoán", """- Truy vấn mục tiêu: `EXPLAIN (ANALYZE, BUFFERS) SELECT count(*) FROM events WHERE created_at >= now() - interval '7 days';` xem dùng Index Scan hay Seq Scan, `shared read` bao nhiêu.
- Kích thước: `SELECT pg_size_pretty(pg_relation_size('events')), pg_size_pretty(pg_indexes_size('events'));`.
- Tương quan vật lý: `SELECT correlation FROM pg_stats WHERE tablename = 'events' AND attname = 'created_at';` Giá trị gần 1 nghĩa là thứ tự vật lý khớp thứ tự thời gian, điều kiện lý tưởng cho BRIN.
- Tác động của DELETE: `pg_stat_user_tables` (`n_dead_tup`, `last_autovacuum`), tốc độ sinh WAL (so `pg_current_wal_lsn()` theo thời gian), `replay_lag` trong lúc job chạy.
- Tải ghi: bảng append-only nên chèn vào cuối; đây là lý do dữ liệu có tương quan cao."""],
		["3. Nguyên nhân gốc vật lý", """- B-tree lưu một entry cho mỗi dòng nên kích thước tỉ lệ với số dòng; với khoá tăng đơn điệu như thời gian thì chỉ các lá bên phải nóng, nhưng toàn bộ vẫn phải bảo trì và chiếm bộ nhớ khi truy vấn quét nhiều.
- DELETE hàng loạt không trả dung lượng: nó đánh dấu xmax cho từng tuple, ghi WAL cho từng dòng, rồi chờ VACUUM dọn; dung lượng được tái sử dụng nhưng file không co lại, và dòng chết nằm lẫn dòng sống làm quét chậm.
- Bảng đơn khối không cho phép bỏ qua phần dữ liệu cũ khi truy vấn mà không có index; có index thì chi phí nằm ở index lớn.
Partition theo thời gian biến mỗi khoảng thành một bảng vật lý riêng: truy vấn có điều kiện thời gian chỉ chạm vài partition (partition pruning), và xoá dữ liệu cũ là bỏ nguyên một bảng."""],
		["4. Phương án A/B/C", """A. Giữ bảng đơn, thêm BRIN thay B-tree.
`CREATE INDEX ... USING brin (created_at) WITH (pages_per_range = 32);` BRIN lưu min/max theo nhóm trang liền nhau, nên cực nhỏ. Ưu: nhỏ, rẻ khi ghi. Nhược: chỉ hiệu quả khi tương quan vật lý cao; trả về cả khối trang (lossy), cần recheck; không giải quyết bài toán xoá.

B. Declarative partitioning theo RANGE `created_at` (mỗi ngày/tuần/tháng một partition), index từng partition (B-tree cho phạm vi cần, BRIN cho cột thời gian).
Ưu: pruning, xoá bằng DROP/DETACH, vacuum và index theo từng partition nhỏ, partition cũ có thể chuyển lưu trữ rẻ. Nhược: phải tạo partition trước (tự động hoá), khoá chính/unique phải chứa cột partition, quá nhiều partition làm chậm lập kế hoạch.

C. Dùng extension chuyên dụng (TimescaleDB hoặc pg_partman để tự động hoá).
Ưu: tự động tạo/hết hạn chunk, nén (Timescale). Nhược: phụ thuộc extension và giấy phép/phiên bản; pg_partman chỉ là công cụ quản trị partition, không thay đổi bản chất B.

Chọn B (có thể quản bằng pg_partman hoặc job riêng), với BRIN trên cột thời gian và B-tree chỉ cho khoá tra cứu thật cần thiết."""],
		["5. Cách làm", """1. Tạo bảng cha: `CREATE TABLE events (id bigint GENERATED ALWAYS AS IDENTITY, created_at timestamptz NOT NULL, user_id bigint, payload jsonb, PRIMARY KEY (id, created_at)) PARTITION BY RANGE (created_at);` Khoá chính phải chứa cột partition.
2. Tạo partition: `CREATE TABLE events_2026_12 PARTITION OF events FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');` Tự động hoá việc tạo trước vài kỳ tới bằng job/pg_partman; để cảnh báo nếu thiếu partition (chèn dòng không có partition sẽ lỗi, trừ khi có partition DEFAULT).
3. Index: tạo trên bảng cha thì áp cho mọi partition; với cột thời gian dùng BRIN: `CREATE INDEX ON events USING brin (created_at);` Muốn tránh khoá khi gắn partition có sẵn dữ liệu: tạo bảng riêng, nạp, tạo index và CHECK, rồi `ATTACH PARTITION`.
4. Retention: `ALTER TABLE events DETACH PARTITION events_2026_08 CONCURRENTLY;` (PG14+; không dùng trong transaction block) rồi `DROP TABLE events_2026_08;` hoặc lưu trữ ra object storage trước. Không cần VACUUM, WAL gần như không đáng kể.
5. Migration dữ liệu cũ sang bảng phân vùng: tạo bảng mới, chuyển từng khoảng bằng batch, sau đó đổi tên trong transaction ngắn (xem case migration)."""],
		["6. Rollout, rollback, đo lại", """Rollout:
1. Dựng bảng phân vùng song song, ghi kép (hoặc backfill rồi chuyển) và so sánh số dòng theo ngày.
2. Chuyển truy vấn đọc, đối chiếu `EXPLAIN` thấy partition pruning: các partition ngoài khoảng bị loại, với tham số chỉ biết lúc chạy thì xuất hiện `Subplans Removed`.
3. Cắt ghi sang bảng mới bằng một thao tác ngắn; giữ bảng cũ một thời gian.
Rollback: trỏ lại bảng cũ vì còn nguyên; partition mới không ảnh hưởng ai.

Đo lại: kích thước index (BRIN nhỏ hơn B-tree rất nhiều lần, đo thực tế trên dữ liệu của bạn), thời gian truy vấn 7 ngày, `Buffers: shared read`, thời gian retention (DROP gần như tức thì so với DELETE hàng giờ), WAL sinh ra và replica lag lúc xoá, thời gian lập kế hoạch theo số partition (`EXPLAIN` hiện Planning Time).
Giám sát tương quan BRIN theo thời gian: nếu có dòng chèn muộn/đảo thứ tự, tương quan giảm và BRIN kém hiệu quả."""],
		["7. Bài học & bẫy phỏng vấn", """- BRIN chỉ tốt khi thứ tự vật lý tương quan với cột: dữ liệu append-only theo thời gian. Bảng bị UPDATE/DELETE nhiều và chèn vào chỗ trống phá tương quan; nêu `pg_stats.correlation`.
- Retention bằng DROP/DETACH partition thay vì DELETE: không bloat, không WAL lớn, không vacuum.
- Bẫy: quá nhiều partition nhỏ làm chậm lập kế hoạch và tốn bộ nhớ; chọn kỳ vừa phải (ngày/tuần/tháng), đo.
- Bẫy: truy vấn không có điều kiện trên cột partition sẽ quét mọi partition; ép app luôn có khoảng thời gian.
- Bẫy: unique/PK toàn cục không thể mà không chứa cột partition; nếu cần duy nhất toàn cục theo id phải xử lý riêng.
- Với bảng chỉ INSERT: các tham số `autovacuum_vacuum_insert_*` (PG13+) giúp vacuum đặt visibility map/freeze kịp, để index-only scan hiệu quả.
- Staff: chốt trade-off tạo partition tự động và cảnh báo thiếu partition, vì thiếu là lỗi ghi."""],
	],
	"diagram": """  events (cha, PARTITION BY RANGE created_at)
   |
   +-- events_2026_10  [BRIN created_at] --> DETACH+DROP
   +-- events_2026_11  [BRIN created_at]     (retention)
   +-- events_2026_12  [BRIN created_at]  <-- ghi hiện tại
   +-- events_2027_01  (tạo trước)

 Truy vấn: WHERE created_at >= now()-'7 days'
     |
     v  partition pruning
  chỉ quét 1-2 partition, BRIN chọn nhóm trang
  BRIN: [min..max] mỗi pages_per_range trang
 DELETE hàng loạt: WAL lớn + bloat   (tránh)
 DROP partition: tức thì, không bloat""",
	"code": """CREATE TABLE events (
  id         bigint GENERATED ALWAYS AS IDENTITY,
  created_at timestamptz NOT NULL,
  user_id    bigint,
  payload    jsonb,
  PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE events_2026_12 PARTITION OF events
  FOR VALUES FROM ('2026-12-01') TO ('2027-01-01');

CREATE INDEX events_created_brin
  ON events USING brin (created_at)
  WITH (pages_per_range = 32);

-- Kiểm tra tương quan vật lý
SELECT attname, correlation
FROM pg_stats
WHERE tablename = 'events_2026_12' AND attname = 'created_at';

-- Pruning
EXPLAIN (ANALYZE, BUFFERS)
SELECT count(*) FROM events
WHERE created_at >= now() - interval '7 days';

-- Retention (PG14+, ngoài transaction block)
ALTER TABLE events DETACH PARTITION events_2026_08 CONCURRENTLY;
DROP TABLE events_2026_08;""",
	"qa_q": "Sau khi chuyển sang BRIN, truy vấn theo created_at vẫn quét gần như toàn bộ bảng. Bạn nghi điều gì và kiểm tra thế nào?",
	"qa_a": "Tôi nghi tương quan vật lý giữa created_at và vị trí trang đã bị phá. BRIN lưu min/max theo nhóm trang liền kề, nên chỉ loại được nhóm khi các giá trị trong nhóm chụm lại. Nếu dữ liệu chèn muộn đảo thứ tự, UPDATE làm tuple dịch chuyển, hoặc VACUUM cho phép chèn vào chỗ trống ở đầu bảng, thì khoảng min/max của mỗi nhóm trải rất rộng và gần như mọi nhóm đều khớp. Kiểm tra bằng pg_stats.correlation của cột (gần 1 là tốt), EXPLAIN ANALYZE xem số trang Heap Blocks lossy, và so sánh với B-tree. Cách xử lý: phân partition nhỏ theo thời gian để tăng tính cục bộ, giảm pages_per_range để mịn hơn, CLUSTER lại partition cũ đã đóng (cần khoá nên làm với partition không còn ghi), hoặc dùng B-tree cho cột đó nếu dữ liệu vốn không tuần tự.",
})
