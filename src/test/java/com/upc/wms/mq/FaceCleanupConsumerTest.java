package com.upc.wms.mq;

import com.upc.wms.common.BusinessException;
import com.upc.wms.service.face.FaceServiceClient;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.AmqpRejectAndDontRequeueException;

import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

class FaceCleanupConsumerTest {

    private final FaceServiceClient faceProfiles = mock(FaceServiceClient.class);

    private FaceCleanupMessage message(String id) {
        return FaceCleanupMessage.builder()
                .messageId(id)
                .userId(9001L)
                .createdAt("2026-11-29T17:22:33")
                .build();
    }

    @Test
    void nullMessage_isDroppedWithoutCallingFaceService() {
        FaceCleanupConsumer consumer = new FaceCleanupConsumer(faceProfiles);

        consumer.handle(null);

        verify(faceProfiles, never()).delete(anyLong(), anyString());
    }

    @Test
    void missingUserId_isDroppedWithoutCallingFaceService() {
        FaceCleanupConsumer consumer = new FaceCleanupConsumer(faceProfiles);

        consumer.handle(FaceCleanupMessage.builder().messageId("m").build());

        verify(faceProfiles, never()).delete(anyLong(), anyString());
    }

    @Test
    void deleteSuccess_isAcknowledgedWithoutRethrowing() {
        FaceCleanupConsumer consumer = new FaceCleanupConsumer(faceProfiles);

        consumer.handle(message("msg-1"));

        verify(faceProfiles).delete(eq(9001L), eq("2026-11-29T17:22:33"));
    }

    @Test
    void faceServiceUnavailable_rejectsWithoutRequeue_forRetry() {
        FaceCleanupConsumer consumer = new FaceCleanupConsumer(faceProfiles);
        doThrow(new BusinessException(503, "人脸识别服务暂不可用"))
                .when(faceProfiles).delete(eq(9001L), eq("2026-11-29T17:22:33"));

        assertThrows(AmqpRejectAndDontRequeueException.class,
                () -> consumer.handle(message("msg-1")));
    }
}
