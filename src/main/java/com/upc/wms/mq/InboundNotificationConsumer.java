package com.upc.wms.mq;

import com.upc.wms.config.RabbitMqConfig;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Duration;

/**
 * 入库完成通知消费者。
 * <p>
 * 幂等消费：以 messageId 作为 Redis 键，用 {@code setIfAbsent}（对应 Redis SETNX）
 * 原子地抢占去重标记。首次处理写入成功返回 true；重复投递时键已存在返回 false，
 * 直接跳过，从而保证「重复投递只处理一次」。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class InboundNotificationConsumer {

    private static final String DEDUP_KEY_PREFIX = "mq:inbound:consumed:";
    /** 去重标记保留时长，覆盖 RabbitMQ 可能的重投窗口 */
    private static final Duration DEDUP_TTL = Duration.ofDays(7);

    private final StringRedisTemplate stringRedisTemplate;

    @RabbitListener(queues = RabbitMqConfig.QUEUE)
    public void handle(InboundCompletedMessage message) {
        if (message == null || message.getMessageId() == null) {
            log.warn("收到空消息或缺少 messageId，直接丢弃");
            return;
        }
        String dedupKey = DEDUP_KEY_PREFIX + message.getMessageId();
        // 原子去重：SET key value NX EX ttl，返回 true 表示首次处理
        Boolean first = stringRedisTemplate.opsForValue().setIfAbsent(dedupKey, "1", DEDUP_TTL);
        if (!Boolean.TRUE.equals(first)) {
            log.warn("重复消息，跳过处理：messageId={}, inboundNo={}",
                    message.getMessageId(), message.getInboundNo());
            return;
        }
        try {
            process(message);
        } catch (RuntimeException ex) {
            // 业务处理失败时删除去重标记，允许消息重投后重试，避免被误判为重复导致消息丢失
            stringRedisTemplate.delete(dedupKey);
            throw ex;
        }
    }

    /**
     * 业务处理：向 ERP/MES 或相关系统推送入库完成通知（此处以日志模拟）。
     * 抽成可复写方法，便于测试业务抛异常时的重试行为。
     */
    protected void process(InboundCompletedMessage message) {
        log.info("处理入库完成通知：messageId={}, inboundNo={}, inboundId={}, warehouseId={}",
                message.getMessageId(), message.getInboundNo(), message.getInboundId(), message.getWarehouseId());
    }
}
