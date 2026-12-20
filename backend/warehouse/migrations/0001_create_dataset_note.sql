-- The analytics tables arrive in phase 3. This view proves the pipeline end to end.
CREATE OR REPLACE VIEW {dataset}.v1_schema_version AS SELECT 1 AS version
