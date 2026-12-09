CREATE TABLE sensor (
  id    TEXT PRIMARY KEY,
  kind  TEXT NOT NULL CHECK (kind IN ('thermostat', 'weather')),
  name  TEXT,            -- display name; defaults to id
  color TEXT             -- CSS color; defaults to a palette slot
) STRICT;

CREATE TABLE reading (
  sensor_id TEXT NOT NULL REFERENCES sensor(id),
  ts        INTEGER NOT NULL,   -- unix seconds, UTC
  current   REAL,               -- °C
  setpoint  REAL,               -- °C; NULL for weather
  heating   INTEGER,            -- 0/1; NULL for weather
  PRIMARY KEY (sensor_id, ts)
) STRICT, WITHOUT ROWID;

INSERT INTO sensor (id, kind, name) VALUES ('outside', 'weather', 'Outside');
