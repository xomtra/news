-- Daily subscribers of the news channel (ADR 075 §8). Nothing else is kept in D1:
-- no IP address, no installation, no time of day.
CREATE TABLE daily (
  day TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  version TEXT NOT NULL,
  edition TEXT NOT NULL,
  count INTEGER NOT NULL CHECK (count >= 0),
  PRIMARY KEY (day, version, edition)
) WITHOUT ROWID;
