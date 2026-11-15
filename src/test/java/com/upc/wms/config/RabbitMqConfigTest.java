package com.upc.wms.config;

import org.junit.jupiter.api.Test;
import org.springframework.amqp.core.Binding;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.TopicExchange;

import static org.assertj.core.api.Assertions.assertThat;

class RabbitMqConfigTest {

    @Test
    void declaresDurableQueueAndTopicExchangeWithBinding() {
        RabbitMqConfig config = new RabbitMqConfig();

        Queue queue = config.inboundCompletedQueue();
        TopicExchange exchange = config.inboundExchange();
        Binding binding = config.inboundCompletedBinding();

        assertThat(queue.getName()).isEqualTo(RabbitMqConfig.QUEUE);
        assertThat(queue.isDurable()).isTrue();
        assertThat(exchange.getName()).isEqualTo(RabbitMqConfig.EXCHANGE);
        assertThat(exchange.isDurable()).isTrue();
        assertThat(binding.getExchange()).isEqualTo(RabbitMqConfig.EXCHANGE);
        assertThat(binding.getDestination()).isEqualTo(RabbitMqConfig.QUEUE);
        assertThat(binding.getRoutingKey()).isEqualTo(RabbitMqConfig.ROUTING_KEY);
    }
}
