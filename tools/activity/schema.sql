CREATE TABLE IF NOT EXISTS activity_totals (
    day TEXT NOT NULL,
    version TEXT NOT NULL,
    active INTEGER NOT NULL CHECK (active > 0),
    regular INTEGER NOT NULL CHECK (regular BETWEEN 0 AND active),
    PRIMARY KEY (day, version)
) WITHOUT ROWID;
