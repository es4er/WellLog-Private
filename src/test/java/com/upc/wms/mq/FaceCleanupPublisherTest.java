package com.upc.wms.mq;

import com.upc.wms.config.RabbitMqConfig;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.amqp.core.MessagePostProcessor;
import org.springframework.amqp.rabbit.core.RabbitTemplate;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

class FaceCleanupPublisherTest {

    @Test
    void publish_sendsCleanupMessageToExchangeWithGeneratedMessageId() {
        RabbitTemplate rabbitTemplate = mock(RabbitTemplate.class);
        FaceCleanupPublisher publisher = new FaceCleanupPublisher(rabbitTemplate);

        publisher.publish(9001L, "2026-11-29T17:22:33");

        ArgumentCaptor<FaceCleanupMessage> captor = ArgumentCaptor.forClass(FaceCleanupMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMqConfig.FACE_CLEANUP_EXCHANGE),
                eq(RabbitMqConfig.FACE_CLEANUP_ROUTING_KEY),
                captor.capture(),
                any(MessagePostProcessor.class));

        FaceCleanupMessage message = captor.getValue();
        assertThat(message.getMessageId()).isNotBlank();
        assertThat(message.getUserId()).isEqualTo(9001L);
        assertThat(message.getCreatedAt()).isEqualTo("2026-11-29T17:22:33");
        assertThat(message.getOccurredAt()).isPositive();
    }
}
