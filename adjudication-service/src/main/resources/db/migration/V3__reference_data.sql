-- Members, plans, providers, rates and rule settings, which used to be written in Java. A change here counts for the
-- next claim, without a release (rule_settings and covered_services: after a restart).

CREATE TABLE plans (
    code       VARCHAR(32)    PRIMARY KEY,
    deductible NUMERIC(12, 2) NOT NULL CHECK (deductible >= 0),
    plan_share NUMERIC(5, 4)  NOT NULL CHECK (plan_share BETWEEN 0 AND 1)   -- 0.80 = the plan pays 80%
);

CREATE TABLE members (
    member_id              VARCHAR(32)    PRIMARY KEY,
    name                   VARCHAR(200)   NOT NULL,
    plan_code              VARCHAR(32)    NOT NULL REFERENCES plans (code),
    coverage_start         DATE           NOT NULL,
    coverage_end           DATE,                                 -- empty = still covered
    -- What they had already paid when we took them over. What our own paid claims add is in deductible_ledger.
    opening_deductible_met NUMERIC(12, 2) NOT NULL DEFAULT 0 CHECK (opening_deductible_met >= 0),
    CHECK (coverage_end IS NULL OR coverage_end >= coverage_start)
);

CREATE TABLE providers (
    npi        CHAR(10)     PRIMARY KEY,
    name       VARCHAR(200) NOT NULL,
    in_network BOOLEAN      NOT NULL
);

CREATE TABLE fee_schedule (
    provider_npi CHAR(10)       NOT NULL REFERENCES providers (npi),
    cpt_code     VARCHAR(5)     NOT NULL,
    allowed      NUMERIC(12, 2) NOT NULL CHECK (allowed >= 0),
    PRIMARY KEY (provider_npi, cpt_code)
);

-- Services the plans cover at all.
CREATE TABLE covered_services (
    cpt_code VARCHAR(5) PRIMARY KEY
);
INSERT INTO covered_services (cpt_code)
VALUES ('99212'), ('99213'), ('99214'), ('99215'), ('36415'), ('80053');

-- Exactly one row.
CREATE TABLE rule_settings (
    only_row                        BOOLEAN       PRIMARY KEY DEFAULT TRUE CHECK (only_row),
    max_claims_per_provider_per_day INTEGER       NOT NULL CHECK (max_claims_per_provider_per_day > 0),
    out_of_network_share            NUMERIC(5, 4) NOT NULL CHECK (out_of_network_share BETWEEN 0 AND 1)
);
INSERT INTO rule_settings (max_claims_per_provider_per_day, out_of_network_share) VALUES (25, 0.60);

-- What a member can do about a decision. The words come from the plan's guide (claims-copilot/rag/docs).
CREATE TABLE reason_codes (
    code      VARCHAR(64) PRIMARY KEY,
    next_step TEXT        NOT NULL
);
INSERT INTO reason_codes (code, next_step) VALUES
    ('DUPLICATE_CLAIM', 'The member does not need to do anything or appeal: the original claim stands. If this was really a second service, the provider sends a corrected claim.'),
    ('COVERAGE_TERMINATED', 'If the member believes their coverage was active, they contact member services with proof of coverage. They can also appeal within 180 days.'),
    ('PROVIDER_VISIT_LIMIT', 'Nothing to do now: a claims reviewer checks it, usually within 10 business days.'),
    ('ELIGIBILITY_UNAVAILABLE', 'Nothing to do now: the claim is waiting, not denied.');

-- For listing a member's latest decisions, and for the duplicate check.
CREATE INDEX adjudications_member_latest ON adjudications (member_id, adjudicated_at DESC);
CREATE INDEX claim_history_member_day ON claim_history (member_id, date_of_service);
