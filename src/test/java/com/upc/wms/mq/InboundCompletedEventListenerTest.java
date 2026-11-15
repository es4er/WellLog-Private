package com.upc.wms.mq;

import com.upc.wms.entity.InInboundOrder;
import org.junit.jupiter.api.Test;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

class InboundCompletedEventListenerTest {

    @Test
    void onInboundConfirmed_delegatesToPublisher() {
        InboundNotificationPublisher publisher = mock(InboundNotificationPublisher.class);
        InboundCompletedEventListener listener = new InboundCompletedEventListener(publisher);
        InInboundOrder order = new InInboundOrder();

        listener.onInboundConfirmed(new InboundCompletedEvent(this, order));

        verify(publisher).publish(order);
    }
}
