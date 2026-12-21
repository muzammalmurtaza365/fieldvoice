CREATE OR REPLACE VIEW {dataset}.v1_answers AS
SELECT interview_id, organization_id, study_id, participant_key, question_id, kind, number, choice
FROM {dataset}.answers
