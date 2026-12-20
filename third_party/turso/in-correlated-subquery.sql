    CREATE TABLE tc (
        id INTEGER PRIMARY KEY,
        val INTEGER
    );
    CREATE TABLE sc (
        id INTEGER,
        parent_id INTEGER,
        val INTEGER
    );
    INSERT INTO tc VALUES(1, 10);
    INSERT INTO tc VALUES(2, 20);
    INSERT INTO tc VALUES(3, 30);
    INSERT INTO sc VALUES(1, 1, 10);
    INSERT INTO sc VALUES(2, 1, 20);
    INSERT INTO sc VALUES(3, 2, 30);
