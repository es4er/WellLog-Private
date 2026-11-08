package com.upc.wms.mq;

import lombok.RequiredArgsConstructor;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;

/**
 * 入库完成事件监听器（异步消息处理的核心）。
 * <p>
 * - {@link TransactionalEventListener}：仅在 confirmInbound 事务<b>成功提交之后</b>才触发，
 *   保证「数据库已持久化」与「MQ 通知」的一致性，避免回滚后误发通知。
 * - {@link Async}：由独立线程池 inboundNotifyExecutor 执行，HTTP 请求不阻塞。
 */
@Component
@RequiredArgsConstructor
public class InboundCompletedEventListener {

    private final InboundNotificationPublisher publisher;

    @Async("inboundNotifyExecutor")
    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void onInboundConfirmed(InboundCompletedEvent event) {
        publisher.publish(event.getOrder());
    }
}
