package com.upc.wms.config;

import org.junit.jupiter.api.Test;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import static org.assertj.core.api.Assertions.assertThat;

class AsyncConfigTest {

    @Test
    void inboundNotifyExecutor_isConfiguredWithExpectedPool() {
        ThreadPoolTaskExecutor executor = new AsyncConfig().inboundNotifyExecutor(4, 8, 200);

        assertThat(executor.getCorePoolSize()).isEqualTo(4);
        assertThat(executor.getMaxPoolSize()).isEqualTo(8);
        assertThat(executor.getQueueCapacity()).isEqualTo(200);
        assertThat(executor.getThreadNamePrefix()).isEqualTo("inbound-notify-");
    }
}
