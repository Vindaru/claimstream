-- An event Kafka can never take (too large, for example) is set aside with the reason, so the ones behind it still go
-- out. To try again after fixing the cause: UPDATE outbox SET parked_at = NULL, park_reason = NULL WHERE id = ...
ALTER TABLE outbox ADD COLUMN parked_at TIMESTAMPTZ;
ALTER TABLE outbox ADD COLUMN park_reason VARCHAR(128);

DROP INDEX outbox_unpublished;
CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL AND parked_at IS NULL;
