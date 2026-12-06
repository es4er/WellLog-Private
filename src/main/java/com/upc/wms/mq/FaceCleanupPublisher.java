package com.upc.wms.mq;

import com.upc.wms.config.RabbitMqConfig;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.stereotype.Component;

import java.util.UUID;

/**
 * 人脸模板清理任务生产者：删除账号时人脸服务不可用，把清理任务投递到 RabbitMQ。
 * <p>
 * 消息进入持久化队列，即使本服务重启也不会丢失；消费失败会进入死信重试队列，
 * 待人脸服务恢复后自动重试。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class FaceCleanupPublisher {

    private final RabbitTemplate rabbitTemplate;

    /**
     * 投递一条人脸模板清理任务。
     *
     * @param userId    待清理的账号 ID
     * @param createdAt 账号创建时间（ISO-8601 字符串），用于定位模板
     */
    public void publish(Long userId, String createdAt) {
        FaceCleanupMessage message = FaceCleanupMessage.builder()
                .messageId(UUID.randomUUID().toString().replace("-", ""))
                .userId(userId)
                .createdAt(createdAt)
                .occurredAt(System.currentTimeMillis())
                .build();
        rabbitTemplate.convertAndSend(
                RabbitMqConfig.FACE_CLEANUP_EXCHANGE,
                RabbitMqConfig.FACE_CLEANUP_ROUTING_KEY,
                message,
                m -> {
                    m.getMessageProperties().setMessageId(message.getMessageId());
                    return m;
                });
        log.info("已投递人脸清理任务：messageId={}, userId={}", message.getMessageId(), userId);
    }
}
