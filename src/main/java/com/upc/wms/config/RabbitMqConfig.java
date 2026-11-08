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

    /**
     * JSON 消息转换器：默认使用类型推断（INFERRED），
     * 生产端按对象实际类型序列化，消费端按监听方法入参类型反序列化。
     */
    @Bean
    public Jackson2JsonMessageConverter jackson2JsonMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }
}
