-- Structured answers only: scale numbers and choices. Free text stays in PostgreSQL.
CREATE TABLE IF NOT EXISTS {dataset}.answers (
  interview_id STRING NOT NULL,
  organization_id STRING NOT NULL,
  study_id STRING NOT NULL,
  participant_key STRING NOT NULL,
  question_id STRING NOT NULL,
  kind STRING NOT NULL,
  number INT64,
  choice STRING,
  exported_at TIMESTAMP NOT NULL
)
PARTITION BY DATE(exported_at)
CLUSTER BY organization_id, study_id, question_id
