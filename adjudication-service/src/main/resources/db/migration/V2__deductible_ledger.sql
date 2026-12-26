-- How much each member's paid claims have added to their deductible. It used to live only in the service's memory,
-- so a restart forgot it. Written in the same transaction as the decision, so the two can't disagree.
CREATE TABLE deductible_ledger (
    member_id VARCHAR(32)    PRIMARY KEY,
    applied   NUMERIC(12, 2) NOT NULL CHECK (applied >= 0)
);

-- Work it out for claims decided before this table existed: the plan paid 80% of what was left after the deductible
-- (GOLD-PPO is the only plan so far), so deductible part = allowed - plan_pays / 0.80.
INSERT INTO deductible_ledger (member_id, applied)
SELECT member_id, ROUND(SUM(allowed - plan_pays / 0.80), 2)
FROM adjudications
WHERE status = 'PAID'
GROUP BY member_id
HAVING ROUND(SUM(allowed - plan_pays / 0.80), 2) > 0;
