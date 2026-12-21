-- One row per completed interview. No names, phone numbers or text: people appear only as
-- participant_key, the random analytics key, so deleting the PostgreSQL row unlinks them.
CREATE TABLE IF NOT EXISTS {dataset}.interviews (
  interview_id STRING NOT NULL,
  organization_id STRING NOT NULL,
  study_id STRING NOT NULL,
  study_version INT64,
  participant_key STRING NOT NULL,
  status STRING NOT NULL,
  channel STRING,
  started_at TIMESTAMP,
  ended_at TIMESTAMP,
  participant_turns INT64,
  duration_seconds INT64,
  exported_at TIMESTAMP NOT NULL
)
PARTITION BY DATE(exported_at)
CLUSTER BY organization_id, study_id
