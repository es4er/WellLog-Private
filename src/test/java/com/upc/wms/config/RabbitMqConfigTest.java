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

    @Test
    void declaresFaceCleanupQueueWithDeadLetterToRetryQueue() {
        RabbitMqConfig config = new RabbitMqConfig();

        Queue queue = config.faceCleanupQueue();
        Queue retryQueue = config.faceCleanupRetryQueue();
        Binding binding = config.faceCleanupBinding();
        Binding retryBinding = config.faceCleanupRetryBinding();

        assertThat(queue.getName()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_QUEUE);
        assertThat(queue.isDurable()).isTrue();
        assertThat(queue.getArguments())
                .containsEntry("x-dead-letter-exchange", RabbitMqConfig.FACE_CLEANUP_DLX)
                .containsEntry("x-dead-letter-routing-key", RabbitMqConfig.FACE_CLEANUP_RETRY_ROUTING_KEY);

        assertThat(retryQueue.getName()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_RETRY_QUEUE);
        assertThat(retryQueue.isDurable()).isTrue();
        assertThat(retryQueue.getArguments())
                .containsKey("x-message-ttl")
                .containsEntry("x-dead-letter-exchange", RabbitMqConfig.FACE_CLEANUP_EXCHANGE)
                .containsEntry("x-dead-letter-routing-key", RabbitMqConfig.FACE_CLEANUP_ROUTING_KEY);

        assertThat(binding.getExchange()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_EXCHANGE);
        assertThat(binding.getDestination()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_QUEUE);
        assertThat(binding.getRoutingKey()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_ROUTING_KEY);

        assertThat(retryBinding.getExchange()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_DLX);
        assertThat(retryBinding.getDestination()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_RETRY_QUEUE);
        assertThat(retryBinding.getRoutingKey()).isEqualTo(RabbitMqConfig.FACE_CLEANUP_RETRY_ROUTING_KEY);
    }
}
