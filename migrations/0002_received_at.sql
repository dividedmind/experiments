-- received_at: when the server stored the row (unix seconds). Clients sync by it,
-- so late/backdated writes and manual backfills reach them too.
PRAGMA defer_foreign_keys = on;

CREATE TABLE reading_new (
  sensor_id   TEXT NOT NULL REFERENCES sensor(id),
  ts          INTEGER NOT NULL,
  current     REAL,
  setpoint    REAL,
  heating     INTEGER,
  received_at INTEGER NOT NULL DEFAULT (unixepoch()),
  PRIMARY KEY (sensor_id, ts)
) STRICT, WITHOUT ROWID;

INSERT INTO reading_new (sensor_id, ts, current, setpoint, heating, received_at)
  SELECT sensor_id, ts, current, setpoint, heating, ts FROM reading;
DROP TABLE reading;
ALTER TABLE reading_new RENAME TO reading;

-- (on a WITHOUT ROWID table this index also carries sensor_id, ts: the full sync cursor)
CREATE INDEX reading_received ON reading (received_at);

-- INSERT OR REPLACE re-inserts, so it gets a fresh default; plain UPDATEs need this
CREATE TRIGGER reading_touch AFTER UPDATE OF sensor_id, ts, current, setpoint, heating ON reading
BEGIN
  UPDATE reading SET received_at = unixepoch() WHERE sensor_id = NEW.sensor_id AND ts = NEW.ts;
END;
