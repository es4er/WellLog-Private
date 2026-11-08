package com.upc.wms.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableAsync;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

/**
 * 异步执行配置（Java 多线程机制）。
 * <p>
 * 开启 @EnableAsync，并提供一个专门用于「入库完成通知」的线程池，
 * 使确认入库的 HTTP 请求在事务提交后由后台线程异步投递 RabbitMQ，
 * 不阻塞主业务线程。
 */
@Configuration
@EnableAsync
public class AsyncConfig {

    @Bean(name = "inboundNotifyExecutor")
    public ThreadPoolTaskExecutor inboundNotifyExecutor(
            @Value("${wms.async.core-pool-size:4}") int corePoolSize,
            @Value("${wms.async.max-pool-size:8}") int maxPoolSize,
            @Value("${wms.async.queue-capacity:200}") int queueCapacity) {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(corePoolSize);
        executor.setMaxPoolSize(maxPoolSize);
        executor.setQueueCapacity(queueCapacity);
        executor.setThreadNamePrefix("inbound-notify-");
        // 应用优雅停机时等待任务完成，避免消息丢失
        executor.setWaitForTasksToCompleteOnShutdown(true);
        executor.setAwaitTerminationSeconds(30);
        executor.initialize();
        return executor;
    }
}
