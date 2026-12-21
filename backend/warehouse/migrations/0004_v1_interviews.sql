-- Reports read versioned views, never tables, so a table can change without breaking them.
CREATE OR REPLACE VIEW {dataset}.v1_interviews AS
SELECT interview_id, organization_id, study_id, study_version, participant_key, status, channel,
  started_at, ended_at, participant_turns, duration_seconds
FROM {dataset}.interviews
