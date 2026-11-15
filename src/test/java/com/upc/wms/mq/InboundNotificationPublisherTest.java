package com.upc.wms.mq;

import com.upc.wms.config.RabbitMqConfig;
import com.upc.wms.entity.InInboundOrder;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.amqp.core.MessagePostProcessor;
import org.springframework.amqp.rabbit.core.RabbitTemplate;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

class InboundNotificationPublisherTest {

    @Test
    void publish_sendsMessageToExchangeWithGeneratedMessageId() {
        RabbitTemplate rabbitTemplate = mock(RabbitTemplate.class);
        InboundNotificationPublisher publisher = new InboundNotificationPublisher(rabbitTemplate);

        InInboundOrder order = new InInboundOrder();
        order.setInboundId(9001L);
        order.setInboundNo("DEMO-IN-001");
        order.setWarehouseId(9001L);
        order.setInboundBy(9001L);

        publisher.publish(order);

        ArgumentCaptor<InboundCompletedMessage> captor = ArgumentCaptor.forClass(InboundCompletedMessage.class);
        verify(rabbitTemplate).convertAndSend(
                eq(RabbitMqConfig.EXCHANGE),
                eq(RabbitMqConfig.ROUTING_KEY),
                captor.capture(),
                any(MessagePostProcessor.class));

        InboundCompletedMessage message = captor.getValue();
        assertThat(message.getMessageId()).isNotBlank();
        assertThat(message.getInboundId()).isEqualTo(9001L);
        assertThat(message.getInboundNo()).isEqualTo("DEMO-IN-001");
        assertThat(message.getWarehouseId()).isEqualTo(9001L);
        assertThat(message.getOperatedBy()).isEqualTo(9001L);
    }
}
