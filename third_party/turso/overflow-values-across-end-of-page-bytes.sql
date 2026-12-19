    PRAGMA page_size = 512;
    CREATE TABLE s(i INTEGER, pad TEXT, n INTEGER, r REAL, big BLOB, tail TEXT);
    WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 520)
    INSERT INTO s SELECT i, substr(hex(zeroblob(i)), 1, i), i * 7205759403792, i + 0.5, zeroblob(600), 't' || i FROM n;
