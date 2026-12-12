# pocket-postgres

App ôn phỏng vấn Senior/Staff về **PostgreSQL** trên Pocket CHIP (GTK 480×272). Phạm vi: PostgreSQL: MVCC, index/EXPLAIN, lock/isolation, migration không downtime, replication/HA, Outbox/CDC.
Engine dùng chung: `../pocket-techkit` (xem README đó để biết 10 chế độ, SRS, Mock, quy trình học).

## Nội dung hiện có
| Loại | Số lượng |
|---|---|
| Bài học 3 cấp | 14 |
| Bài ngắn 60s | 17 |
| Bài dài (case study) | 10 |
| Sự cố 25s | 14 |
| Quiz | 25 |
| Dạng đề / câu luyện | 8 / 40 |
| Why-Not (tự giải thích) | 35 |
| PV tự luận (rubric) | 10 |
| Lab viết code | 24 |

8 chủ đề: Index & Query Plan; MVCC & Vacuum; Transaction, Isolation & Lock; Concurrency Patterns (Oversell/Queue); Schema, Constraint & Types; Search & JSONB; Scale, Replication & HA; Migration, Ops & Outbox/CDC.

## Cấu trúc
- `pg_data.py` — `SPEC` chính (+ nối `*_cases.py`, `*_labs.py` ở cuối file).
- `pg_cases.py` — bài dài bổ sung. `pg_labs.py` — lab.
- Launcher `pocket-postgres` + `pocket-postgres.desktop`.

## Sửa nội dung
Đọc `../pocket-techkit/CONTENT_SCHEMA.md`, rồi kiểm tra: `python3 -I ../pocket-techkit/lint_content.py pg_data.py` (phải 0 lỗi).
Số phiên bản/tính năng nêu trong bài phải chắc chắn; chỗ chưa xác minh ghi rõ "chưa xác minh".
Deploy lên CHIP: `../pocket-techkit/deploy_all.sh` (chỉ khi chủ dự án đồng ý).
