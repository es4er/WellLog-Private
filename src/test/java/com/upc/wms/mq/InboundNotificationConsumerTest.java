package com.upc.wms.mq;

import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.time.Duration;

import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class InboundNotificationConsumerTest {

    private final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    @SuppressWarnings("unchecked")
    private final ValueOperations<String, String> values = mock(ValueOperations.class);

    private InboundCompletedMessage message(String id) {
        return InboundCompletedMessage.builder()
                .messageId(id)
                .inboundId(9001L)
                .inboundNo("DEMO-IN-001")
                .warehouseId(9001L)
                .build();
    }

    @Test
    void nullMessage_isDroppedWithoutTouchingRedis() {
        InboundNotificationConsumer consumer = new InboundNotificationConsumer(redis);

        consumer.handle(null);

        verify(redis, never()).opsForValue();
    }

    @Test
    void missingMessageId_isDroppedWithoutTouchingRedis() {
        InboundNotificationConsumer consumer = new InboundNotificationConsumer(redis);

        consumer.handle(InboundCompletedMessage.builder().inboundNo("DEMO-IN-001").build());

        verify(redis, never()).opsForValue();
    }

    @Test
    void firstDelivery_setsDedupKey_andProcesses() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.setIfAbsent(anyString(), eq("1"), any(Duration.class))).thenReturn(true);

        InboundNotificationConsumer consumer = spy(new InboundNotificationConsumer(redis));
        consumer.handle(message("msg-1"));

        verify(values).setIfAbsent("mq:inbound:consumed:msg-1", "1", Duration.ofDays(7));
        verify(consumer).process(argThat(m -> "msg-1".equals(m.getMessageId())));
    }

    @Test
    void duplicateDelivery_isSkipped() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.setIfAbsent(anyString(), eq("1"), any(Duration.class))).thenReturn(false);

        InboundNotificationConsumer consumer = spy(new InboundNotificationConsumer(redis));
        consumer.handle(message("msg-1"));

        verify(consumer, never()).process(any());
    }

    @Test
    void businessFailure_deletesDedupKey_andRethrows_soRedeliveryCanRetry() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.setIfAbsent(anyString(), eq("1"), any(Duration.class))).thenReturn(true);

        InboundNotificationConsumer consumer = spy(new InboundNotificationConsumer(redis));
        doThrow(new RuntimeException("boom")).when(consumer).process(any());

        assertThrows(RuntimeException.class, () -> consumer.handle(message("msg-1")));
        verify(redis).delete("mq:inbound:consumed:msg-1");
    }
}
