-- Makes the members, providers and rates in claimstream_test_data.sql known to the rules engine and the copilot.
-- Run it after that file, on a test stack only. Safe to run again.
-- The date of birth, SSN, email, phone and address stay behind in testdata: the engine has no use for them.
BEGIN;
INSERT INTO adjudication.plans (code, deductible, plan_share)
SELECT DISTINCT plan_code, deductible, plan_share FROM testdata.members
ON CONFLICT DO NOTHING;

INSERT INTO adjudication.members (member_id, name, plan_code, coverage_start, coverage_end, opening_year)
SELECT member_id, first_name || ' ' || last_name, plan_code, coverage_start, coverage_end, 2026
FROM testdata.members
ON CONFLICT DO NOTHING;

INSERT INTO adjudication.providers (npi, name, in_network) SELECT npi, name, in_network FROM testdata.providers
ON CONFLICT DO NOTHING;

INSERT INTO adjudication.fee_schedule (provider_npi, cpt_code, allowed)
SELECT npi, cpt_code, allowed FROM testdata.fee_schedule
ON CONFLICT DO NOTHING;

-- The file's claims arrive already decided, so what they added to each deductible is filled in here.
INSERT INTO adjudication.deductible_ledger (member_id, plan_year, applied)
SELECT member_id, 2026, deductible_met FROM testdata.members WHERE deductible_met > 0
ON CONFLICT DO NOTHING;
COMMIT;
