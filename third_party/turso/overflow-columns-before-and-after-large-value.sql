    PRAGMA page_size = 512;
    CREATE TABLE t(a INTEGER, b TEXT, big TEXT, c INTEGER, d TEXT, e REAL);
    WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 40)
    INSERT INTO t SELECT i, 'b' || i, substr(hex(zeroblob(1500 + i * 37)), 1, 1500 + i * 37), i * 1000000007, 'd' || i, i / 4.0 FROM n;
