package com.upc.wms.mq;

import com.upc.wms.config.RabbitMqConfig;
import com.upc.wms.entity.InInboundOrder;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.stereotype.Component;

import java.util.UUID;

/**
 * 入库完成通知生产者：把入库结果封装成 JSON 消息投递到 RabbitMQ。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class InboundNotificationPublisher {

    private final RabbitTemplate rabbitTemplate;

    /**
     * 投递一条「入库完成」通知。
     *
     * @param order 已完成入库的单据
     */
    public void publish(InInboundOrder order) {
        InboundCompletedMessage message = buildMessage(order);
        rabbitTemplate.convertAndSend(
                RabbitMqConfig.EXCHANGE,
                RabbitMqConfig.ROUTING_KEY,
                message,
                m -> {
                    // 同时把 messageId 写入 AMQP 消息头，便于运维侧追踪
                    m.getMessageProperties().setMessageId(message.getMessageId());
                    return m;
                });
        log.info("已投递入库完成通知：messageId={}, inboundNo={}", message.getMessageId(), order.getInboundNo());
    }

    private InboundCompletedMessage buildMessage(InInboundOrder order) {
        return InboundCompletedMessage.builder()
                .messageId(UUID.randomUUID().toString().replace("-", ""))
                .inboundId(order.getInboundId())
                .inboundNo(order.getInboundNo())
                .warehouseId(order.getWarehouseId())
                .receiptId(order.getReceiptId())
                .operatedBy(order.getInboundBy())
                .inboundAt(order.getInboundAt() == null ? null : order.getInboundAt().toString())
                .occurredAt(System.currentTimeMillis())
                .build();
    }
}
