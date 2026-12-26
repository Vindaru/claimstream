package com.claimstream.adjudicationservice;

import com.claimstream.domain.events.Topics;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.common.TopicPartition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Sends the messages on the dead-letter topic through again, once their cause is fixed. Safe to run twice: a claim
 * that was already decided is skipped, and a message that still can't be read goes back to the dead letters.
 *
 * <p>Kafka keeps dead letters for 7 days. For services only (see {@link SecurityConfig}), run by
 * claims-copilot/replay_dead_letters.py.
 */
@RestController
public class DeadLetterReplay {

    private static final Logger LOG = LoggerFactory.getLogger(DeadLetterReplay.class);
    private static final Duration LIMIT = Duration.ofSeconds(60);

    public record Replayed(int replayed) {
    }

    private final ConsumerFactory<String, String> consumers;
    private final KafkaTemplate<String, String> kafka;

    public DeadLetterReplay(ConsumerFactory<String, String> consumers, KafkaTemplate<String, String> kafka) {
        this.consumers = consumers;
        this.kafka = kafka;
    }

    /** Stops at what was there when it started, or after a minute; the next call goes on from the same place. */
    @PostMapping("/api/v1/dead-letters/replay")
    public synchronized Replayed replay() throws Exception {
        var settings = new Properties();
        settings.put(ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, "false");
        int replayed = 0;
        try (var consumer = consumers.createConsumer("adjudication-dlt-replay", null, null, settings)) {
            List<TopicPartition> partitions = consumer.partitionsFor(Topics.CLAIMS_RECEIVED_DLT).stream()
                    .map(p -> new TopicPartition(p.topic(), p.partition())).toList();
            consumer.assign(partitions);
            Map<TopicPartition, Long> ends = consumer.endOffsets(partitions);
            long deadline = System.nanoTime() + LIMIT.toNanos();
            while (System.nanoTime() < deadline
                    && partitions.stream().anyMatch(p -> consumer.position(p) < ends.get(p))) {
                for (ConsumerRecord<String, String> letter : consumer.poll(Duration.ofSeconds(1))) {
                    kafka.send(Topics.CLAIMS_RECEIVED, letter.key(), letter.value()).get(10, TimeUnit.SECONDS);
                    replayed++;
                }
                consumer.commitSync(); // only after Kafka has them all on the main topic
            }
        }
        LOG.info("Sent {} dead letters through again", replayed);
        return new Replayed(replayed);
    }
}
