

PRAGMA foreign_keys = OFF; BEGIN TRANSACTION;
UPDATE "course_runs" SET status='COMPLETED' WHERE (status IS NULL OR status='' AND endDate < date('now'));
SELECT 'Migration completed: default statuses set based on run end dates'; COMMIT
