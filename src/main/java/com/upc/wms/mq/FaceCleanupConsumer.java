package com.upc.wms.mq;

import com.upc.wms.common.BusinessException;
import com.upc.wms.config.RabbitMqConfig;
import com.upc.wms.service.face.FaceServiceClient;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.stereotype.Component;

/**
 * 人脸模板清理任务消费者。
 * <p>
 * 收到清理任务后调用人脸服务删除模板；删除是幂等的，重复消费无副作用。
 * 当人脸服务不可用（{@link BusinessException}）时抛出
 * {@link AmqpRejectAndDontRequeueException}，消息不进立即重投，而是进入
 * 死信交换机 → 带 TTL 的重试队列，30 秒后重新回到主队列再消费，
 * 实现「人脸服务恢复后自动重试」且不丢失任务。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class FaceCleanupConsumer {

    private final FaceServiceClient faceProfiles;

    @RabbitListener(queues = RabbitMqConfig.FACE_CLEANUP_QUEUE)
    public void handle(FaceCleanupMessage message) {
        if (message == null || message.getUserId() == null) {
            log.warn("收到空的人脸清理任务，直接丢弃");
            return;
        }
        try {
            faceProfiles.delete(message.getUserId(), message.getCreatedAt());
            log.info("人脸模板清理完成：messageId={}, userId={}", message.getMessageId(), message.getUserId());
        } catch (BusinessException e) {
            log.warn("人脸模板清理失败，进入重试队列：messageId={}, userId={}",
                    message.getMessageId(), message.getUserId());
            throw new AmqpRejectAndDontRequeueException(e.getMessage(), e);
        }
    }
}
