-- Run once against an existing database. New installs get these from schema.sql.
ALTER TABLE items ADD COLUMN IF NOT EXISTS min_float NUMERIC(8,7);
ALTER TABLE items ADD COLUMN IF NOT EXISTS max_float NUMERIC(8,7);
