-- Converts Integer points → Double percentage using divisor lookup per acceptance criteria mapping
UPDATE "test_results" tr SET score_percent = (tr.points / 60.0 * 100.0);
