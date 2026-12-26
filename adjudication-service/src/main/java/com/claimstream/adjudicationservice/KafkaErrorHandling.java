package com.claimstream.adjudicationservice;

import com.claimstream.domain.events.Topics;
import com.fasterxml.jackson.core.JsonProcessingException;
import org.apache.kafka.common.TopicPartition;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.RecoverableDataAccessException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.transaction.TransactionException;
import org.springframework.util.backoff.FixedBackOff;

/**
 * What to do when a message can't be processed.
 *
 * <ul>
 *   <li>The database is away: keep trying every 2 seconds until it is back. The claim is fine, so giving up on it
 *       would only leave it undecided. The claims behind it need the same database, so waiting costs nothing.</li>
 *   <li>Any other failure: retry twice, 500 ms apart.</li>
 *   <li>Still failing, or a message that can never work (bad JSON, invalid claim): publish it to
 *       {@code claims.received.DLT} and move on. A "poison pill" must not block every claim behind it.
 *       {@link DeadLetterReplay} sends them through again.</li>
 * </ul>
 * Spring Boot plugs this bean into every {@code @KafkaListener} automatically.
 */
@Configuration
public class KafkaErrorHandling {

    private static final FixedBackOff UNTIL_IT_WORKS = new FixedBackOff(2000, FixedBackOff.UNLIMITED_ATTEMPTS);

    @Bean
    DefaultErrorHandler errorHandler(KafkaTemplate<String, String> kafka) {
        var toDeadLetters = new DeadLetterPublishingRecoverer(kafka,
                (record, error) -> new TopicPartition(Topics.CLAIMS_RECEIVED_DLT, -1)); // -1: let Kafka pick
        var handler = new DefaultErrorHandler(toDeadLetters, new FixedBackOff(500, 2));
        handler.addNotRetryableExceptions(JsonProcessingException.class, IllegalArgumentException.class,
                NullPointerException.class);
        handler.setBackOffFunction((record, error) -> databaseIsAway(error) ? UNTIL_IT_WORKS : null); // null: as above
        return handler;
    }

    private static boolean databaseIsAway(Throwable error) {
        for (Throwable cause = error; cause != null; cause = cause.getCause()) {
            if (cause instanceof DataAccessResourceFailureException || cause instanceof TransientDataAccessException
                    || cause instanceof RecoverableDataAccessException || cause instanceof TransactionException) {
                return true;
            }
        }
        return false;
    }
}
