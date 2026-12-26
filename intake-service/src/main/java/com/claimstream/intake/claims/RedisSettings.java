package com.claimstream.intake.claims;

import io.lettuce.core.ClientOptions;
import io.lettuce.core.ClientOptions.DisconnectedBehavior;
import org.springframework.boot.autoconfigure.data.redis.LettuceClientConfigurationBuilderCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * While Redis is gone, a command fails at once instead of queueing until it is back. Postgres takes over (see
 * {@link IdempotencyGate}). The timeouts for a Redis that is there but silent are in application.yml.
 */
@Configuration
class RedisSettings {

    @Bean
    LettuceClientConfigurationBuilderCustomizer failFastWithoutRedis() {
        return client -> client.clientOptions(ClientOptions.builder()
                .disconnectedBehavior(DisconnectedBehavior.REJECT_COMMANDS).build());
    }
}
