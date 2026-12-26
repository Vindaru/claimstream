package com.claimstream.outbox;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.apache.kafka.common.errors.RecordTooLargeException;
import org.apache.kafka.common.errors.SerializationException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Polls the outbox and publishes unsent rows to Kafka, then marks them sent.
 *
 * <p>Delivery is <b>at least once</b>: if the app dies after Kafka acknowledged but before the UPDATE commits,
 * the same rows are sent again on restart. Consumers must therefore be idempotent (the M4 lesson again).
 *
 * <p>{@code FOR UPDATE SKIP LOCKED} lets two relay instances share the table without sending the same row
 * twice at the same moment: each locks a different batch.
 *
 * <p>One event that Kafka can never take must not hold up the rest, so it is parked with the reason. Any other
 * failure is temporary: the row stays unsent and goes out on a later tick.
 */
public class OutboxRelay {

    private static final Logger LOG = LoggerFactory.getLogger(OutboxRelay.class);

    private record Row(long id, String topic, String key, String payload) {
    }

    private final JdbcTemplate jdbc;
    private final TransactionTemplate tx;
    private final KafkaTemplate<String, String> kafka;
    private final int batchSize;

    public OutboxRelay(JdbcTemplate jdbc, TransactionTemplate tx, KafkaTemplate<String, String> kafka,
                       int batchSize) {
        this.jdbc = jdbc;
        this.tx = tx;
        this.kafka = kafka;
        this.batchSize = batchSize;
    }

    /** Runs every few hundred ms. Keeps going while batches come back full, so a backlog drains quickly. */
    @Scheduled(fixedDelayString = "${claimstream.outbox.poll-ms:200}")
    public void publishPending() {
        try {
            int sent;
            do {
                sent = publishBatch();
            } while (sent == batchSize);
        } catch (RuntimeException e) {
            // Kafka down or slow: rows stay unsent and are retried on the next tick. Nothing is lost.
            LOG.warn("Outbox relay will retry: {}", e.getMessage());
        }
    }

    /** @return how many rows were dealt with: published, or parked because they can never be */
    public int publishBatch() {
        Integer done = tx.execute(status -> {
            List<Row> rows = jdbc.query(
                    "SELECT id, topic, msg_key, payload::text FROM outbox WHERE published_at IS NULL"
                            + " AND parked_at IS NULL ORDER BY id LIMIT ? FOR UPDATE SKIP LOCKED",
                    (rs, n) -> new Row(rs.getLong(1), rs.getString(2), rs.getString(3), rs.getString(4)),
                    batchSize);
            Map<Row, CompletableFuture<?>> acks = new LinkedHashMap<>();
            for (Row row : rows) {
                CompletableFuture<?> ack = send(row);
                acks.put(row, ack);
                if (ack.isCompletedExceptionally() && !canNeverBeSent(failure(ack))) {
                    break; // Kafka is not answering: asking again for every row would only add up the timeouts
                }
            }
            return settle(acks);
        });
        return done == null ? 0 : done;
    }

    private CompletableFuture<?> send(Row row) {
        try {
            return kafka.send(row.topic(), row.key(), row.payload());
        } catch (RuntimeException e) {
            return CompletableFuture.failedFuture(e);
        }
    }

    private int settle(Map<Row, CompletableFuture<?>> acks) {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        List<Object[]> sent = new ArrayList<>();
        List<Object[]> parked = new ArrayList<>();
        Throwable temporary = null;
        for (var entry : acks.entrySet()) {
            Row row = entry.getKey();
            Throwable failure = await(entry.getValue(), deadline - System.nanoTime());
            if (failure == null) {
                sent.add(new Object[] {row.id()});
            } else if (canNeverBeSent(failure)) {
                parked.add(new Object[] {root(failure).getClass().getSimpleName(), row.id()});
                LOG.error("Outbox row {} for {} can never be sent and is parked: {}", row.id(), row.topic(),
                        root(failure).getClass().getSimpleName());
            } else {
                temporary = failure;
            }
        }
        jdbc.batchUpdate("UPDATE outbox SET published_at = now() WHERE id = ?", sent);
        jdbc.batchUpdate("UPDATE outbox SET parked_at = now(), park_reason = ? WHERE id = ?", parked);
        if (temporary != null) {
            LOG.warn("Outbox relay will retry {} rows: {}", acks.size() - sent.size() - parked.size(),
                    root(temporary).toString());
        }
        return sent.size() + parked.size();
    }

    public long pendingCount() {
        Long count = jdbc.queryForObject(
                "SELECT count(*) FROM outbox WHERE published_at IS NULL AND parked_at IS NULL", Long.class);
        return count == null ? 0 : count;
    }

    /** @return null once Kafka has the message, otherwise why not */
    private static Throwable await(CompletableFuture<?> ack, long nanos) {
        try {
            ack.get(Math.max(nanos, 0), TimeUnit.NANOSECONDS);
            return null;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("Interrupted while waiting for Kafka", e);
        } catch (ExecutionException | TimeoutException e) {
            return e;
        }
    }

    private static Throwable failure(CompletableFuture<?> failed) {
        return await(failed, 0);
    }

    private static boolean canNeverBeSent(Throwable failure) {
        return root(failure) instanceof RecordTooLargeException || root(failure) instanceof SerializationException;
    }

    private static Throwable root(Throwable failure) {
        Throwable cause = failure;
        while (cause.getCause() != null) {
            cause = cause.getCause();
        }
        return cause;
    }
}
