package com.upc.wms.mq;

import com.upc.wms.entity.InInboundOrder;
import lombok.Getter;
import org.springframework.context.ApplicationEvent;

/**
 * 入库完成领域事件：在 confirmInbound 事务内发布，
 * 由 {@link InboundCompletedEventListener} 在事务提交后消费并异步投递到 RabbitMQ。
 */
@Getter
public class InboundCompletedEvent extends ApplicationEvent {

    private final InInboundOrder order;

    public InboundCompletedEvent(Object source, InInboundOrder order) {
        super(source);
        this.order = order;
    }
}
