-- Invented members and clinics for demos and tests. Loaded only with the Spring profile "sample"; a real deployment
-- gets its members from the insurer's eligibility system. Existing rows are left alone.
INSERT INTO plans (code, deductible, plan_share) VALUES ('GOLD-PPO', 500, 0.80) ON CONFLICT DO NOTHING;
INSERT INTO plan_amendments (plan_code, from_year, deductible, plan_share) VALUES ('GOLD-PPO', 2027, 750, 0.80)
ON CONFLICT DO NOTHING;

INSERT INTO members (member_id, name, plan_code, coverage_start, coverage_end, opening_year,
                     opening_deductible_met) VALUES
    ('M-1001', 'Maria Lopez', 'GOLD-PPO', '2026-01-01', NULL, 2026, 350),
    ('M-2002', 'James Chen', 'GOLD-PPO', '2026-01-01', '2026-09-30', 2026, 0)
ON CONFLICT DO NOTHING;

-- Quick Care's patients (M-3000 to M-3999) and members for load tests (M-9000 to M-9999): deductible already met.
INSERT INTO members (member_id, name, plan_code, coverage_start, opening_year, opening_deductible_met)
SELECT 'M-' || n, 'Patient ' || n, 'GOLD-PPO', '2026-01-01', 2026, 500
FROM generate_series(3000, 9999) AS n
WHERE n < 4000 OR n >= 9000
ON CONFLICT DO NOTHING;

INSERT INTO providers (npi, name, in_network) VALUES
    ('1234567890', 'Dr. Patel Family Clinic', TRUE),
    ('9876543210', 'Quick Care Clinic', TRUE)
ON CONFLICT DO NOTHING;

INSERT INTO fee_schedule (provider_npi, cpt_code, allowed) VALUES
    ('1234567890', '99213', 110),
    ('9876543210', '99213', 110)
ON CONFLICT DO NOTHING;
