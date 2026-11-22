package com.upc.wms.service.face;

import com.upc.wms.common.BusinessException;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.time.Duration;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class FaceAuthStateTest {
    @Test
    void challengeRequiresExactPurposeAndIsOnlyConsumedOnce() {
        StringRedisTemplate redis = mock(StringRedisTemplate.class);
        @SuppressWarnings("unchecked")
        ValueOperations<String, String> values = mock(ValueOperations.class);
        when(redis.opsForValue()).thenReturn(values);
        FaceAuthState state = new FaceAuthState(redis);

        String binding = "profile:7:session-a";
        FaceAuthState.Challenge challenge = state.create(binding);
        String key = "wms:face:challenge:" + challenge.challengeId();
        String stored = binding + ":FRONT";
        verify(values).set(key, stored, Duration.ofSeconds(90));
        when(values.getAndDelete(key)).thenReturn(stored, (String) null);
        assertDoesNotThrow(() -> state.consume(challenge.challengeId(), binding));
        assertThrows(BusinessException.class, () -> state.consume(challenge.challengeId(), binding));

        when(values.getAndDelete(key)).thenReturn(stored);
        assertThrows(BusinessException.class, () -> state.consume(challenge.challengeId(), "login:user:7"));
        assertThrows(BusinessException.class, () -> state.consume(challenge.challengeId(), "profile:7:session-b"));

        when(values.getAndDelete(key)).thenReturn(binding + ":LEFT");
        assertThrows(BusinessException.class, () -> state.consume(challenge.challengeId(), binding));
    }
}
