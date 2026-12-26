-- A deductible is per plan year (the calendar year here), so each year has its own amounts and its own total.

-- New amounts for a plan from a year on. Without a row, the amounts in plans apply to every year.
CREATE TABLE plan_amendments (
    plan_code  VARCHAR(32)    NOT NULL REFERENCES plans (code),
    from_year  INTEGER        NOT NULL,
    deductible NUMERIC(12, 2) NOT NULL CHECK (deductible >= 0),
    plan_share NUMERIC(5, 4)  NOT NULL CHECK (plan_share BETWEEN 0 AND 1),
    PRIMARY KEY (plan_code, from_year)
);

-- The year opening_deductible_met belongs to. Every member so far was taken over in 2026; new ones must say.
ALTER TABLE members ADD COLUMN opening_year INTEGER NOT NULL DEFAULT 2026;
ALTER TABLE members ALTER COLUMN opening_year DROP DEFAULT;

ALTER TABLE deductible_ledger ADD COLUMN plan_year INTEGER NOT NULL DEFAULT 2026;
ALTER TABLE deductible_ledger ALTER COLUMN plan_year DROP DEFAULT;
ALTER TABLE deductible_ledger DROP CONSTRAINT deductible_ledger_pkey;
ALTER TABLE deductible_ledger ADD PRIMARY KEY (member_id, plan_year);

CREATE TEMPORARY TABLE paid_by_year ON COMMIT DROP AS
SELECT a.member_id, EXTRACT(YEAR FROM h.date_of_service)::int AS plan_year,
       SUM(CASE WHEN p.plan_share > 0 THEN a.allowed - a.plan_pays / p.plan_share ELSE 0 END) AS applied
FROM adjudications a
JOIN claim_history h ON h.claim_id = a.claim_id
JOIN members m ON m.member_id = a.member_id
JOIN plans p ON p.code = m.plan_code
WHERE a.status = 'PAID'
GROUP BY 1, 2;

-- Paid claims in one year only: the total is right, it just gets its year.
UPDATE deductible_ledger l SET plan_year = y.plan_year
FROM paid_by_year y
WHERE y.member_id = l.member_id AND (SELECT count(*) FROM paid_by_year o WHERE o.member_id = l.member_id) = 1;

-- Several years were added together: work each one out again from its claims.
DELETE FROM deductible_ledger l
WHERE (SELECT count(*) FROM paid_by_year y WHERE y.member_id = l.member_id) > 1;
INSERT INTO deductible_ledger (member_id, plan_year, applied)
SELECT member_id, plan_year, ROUND(GREATEST(applied, 0), 2)
FROM paid_by_year y
WHERE (SELECT count(*) FROM paid_by_year o WHERE o.member_id = y.member_id) > 1;
