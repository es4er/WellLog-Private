package com.upc.wms.config;

import org.springframework.amqp.core.Binding;
import org.springframework.amqp.core.BindingBuilder;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.QueueBuilder;
import org.springframework.amqp.core.TopicExchange;
import org.springframework.amqp.support.converter.Jackson2JsonMessageConverter;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * RabbitMQ 队列、交换机与序列化配置。
 * <p>
 * 声明一个 topic 交换机 + 一个持久化队列 + 绑定关系，
 * Spring Boot 的 RabbitAdmin 会在启动时自动在 broker 上声明这些资源。
 * <p>
 * Jackson2JsonMessageConverter 同时作用于生产端（RabbitTemplate）与消费端（监听容器），
 * 消息体以 JSON 形式收发，便于跨服务/跨语言集成。
 */
@Configuration
public class RabbitMqConfig {

    /** 入库完成通知交换机 */
    public static final String EXCHANGE = "wms.inbound.exchange";
    /** 入库完成通知队列 */
    public static final String QUEUE = "wms.inbound.completed.queue";
    /** 入库完成通知路由键 */
    public static final String ROUTING_KEY = "inbound.completed";

    /** 人脸模板清理任务交换机 */
    public static final String FACE_CLEANUP_EXCHANGE = "wms.face.cleanup.exchange";
    /** 人脸模板清理任务队列（持久化，任务不丢失） */
    public static final String FACE_CLEANUP_QUEUE = "wms.face.cleanup.queue";
    /** 人脸模板清理任务路由键 */
    public static final String FACE_CLEANUP_ROUTING_KEY = "face.cleanup";
    /** 清理任务死信交换机（消费失败后进入） */
    public static final String FACE_CLEANUP_DLX = "wms.face.cleanup.dlx";
    /** 清理任务重试队列（带 TTL，到期回到主队列） */
    public static final String FACE_CLEANUP_RETRY_QUEUE = "wms.face.cleanup.retry.queue";
    /** 清理任务重试队列绑定路由键 */
    public static final String FACE_CLEANUP_RETRY_ROUTING_KEY = "face.cleanup.retry";
    /** 清理任务重试延迟（毫秒），人脸服务恢复后自动重试的间隔 */
    private static final long FACE_CLEANUP_RETRY_DELAY_MS = 30_000;

    @Bean
    public TopicExchange inboundExchange() {
        return new TopicExchange(EXCHANGE, true, false);
    }

    @Bean
    public Queue inboundCompletedQueue() {
        return QueueBuilder.durable(QUEUE).build();
    }

    @Bean
    public Binding inboundCompletedBinding() {
        return BindingBuilder.bind(inboundCompletedQueue()).to(inboundExchange()).with(ROUTING_KEY);
    }

    @Bean
    public TopicExchange faceCleanupExchange() {
        return new TopicExchange(FACE_CLEANUP_EXCHANGE, true, false);
    }

    @Bean
    public TopicExchange faceCleanupDlx() {
        return new TopicExchange(FACE_CLEANUP_DLX, true, false);
    }

    /** 主清理队列：消费失败的消息经死信交换机进入重试队列。 */
    @Bean
    public Queue faceCleanupQueue() {
        return QueueBuilder.durable(FACE_CLEANUP_QUEUE)
                .withArgument("x-dead-letter-exchange", FACE_CLEANUP_DLX)
                .withArgument("x-dead-letter-routing-key", FACE_CLEANUP_RETRY_ROUTING_KEY)
                .build();
    }

    /** 重试队列：带 TTL，消息到期后经死信交换机回到主队列，实现延迟重试。 */
    @Bean
    public Queue faceCleanupRetryQueue() {
        return QueueBuilder.durable(FACE_CLEANUP_RETRY_QUEUE)
                .withArgument("x-message-ttl", FACE_CLEANUP_RETRY_DELAY_MS)
                .withArgument("x-dead-letter-exchange", FACE_CLEANUP_EXCHANGE)
                .withArgument("x-dead-letter-routing-key", FACE_CLEANUP_ROUTING_KEY)
                .build();
    }

    @Bean
    public Binding faceCleanupBinding() {
        return BindingBuilder.bind(faceCleanupQueue()).to(faceCleanupExchange()).with(FACE_CLEANUP_ROUTING_KEY);
    }

    @Bean
    public Binding faceCleanupRetryBinding() {
        return BindingBuilder.bind(faceCleanupRetryQueue()).to(faceCleanupDlx()).with(FACE_CLEANUP_RETRY_ROUTING_KEY);
    }

    /**
     * JSON 消息转换器：默认使用类型推断（INFERRED），
     * 生产端按对象实际类型序列化，消费端按监听方法入参类型反序列化。
     */
    @Bean
    public Jackson2JsonMessageConverter jackson2JsonMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }
}
