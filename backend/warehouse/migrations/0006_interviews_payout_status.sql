-- Expand: a nullable column. Rows exported before it read NULL, and the export job written for
-- the previous release keeps working because it never names the column.
ALTER TABLE {dataset}.interviews ADD COLUMN IF NOT EXISTS payout_status STRING
