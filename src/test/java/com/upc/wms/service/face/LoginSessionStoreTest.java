package com.upc.wms.service.face;

import com.upc.wms.util.JwtUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.SetOperations;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.time.Instant;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;

class LoginSessionStoreTest {
    private StringRedisTemplate redis;
    @SuppressWarnings("unchecked")
    private ValueOperations<String, String> values;
    @SuppressWarnings("unchecked")
    private SetOperations<String, String> sets;
    private LoginSessionStore store;

    @BeforeEach
    void configure() {
        redis = mock(StringRedisTemplate.class);
        values = mock(ValueOperations.class);
        sets = mock(SetOperations.class);
        when(redis.opsForValue()).thenReturn(values);
        when(redis.opsForSet()).thenReturn(sets);
        var settings = new FaceAuthSettings(true, "http://127.0.0.1:8091", "test-service-key-with-at-least-32-characters");
        store = new LoginSessionStore(redis, settings);
    }

    @Test
    void activateFaceSessionIndexesTheSessionByUser() {
        String token = new JwtUtil().generateFaceToken(7L, "Demo");
        String fingerprint = store.fingerprint(token);

        store.activateFaceSession(token, 7L);

        verify(values).set(eq("wms:session:face:" + fingerprint), eq("1"), any());
        verify(sets).add("wms:session:user:face:7", fingerprint);
        verify(redis).expire(eq("wms:session:user:face:7"), any());
    }

    @Test
    void revokeAllFaceSessionsRemovesEveryIndexedFaceSession() {
        when(sets.members("wms:session:user:face:7")).thenReturn(Set.of("fp-1", "fp-2"));

        store.revokeAllFaceSessions(7L);

        verify(redis).delete("wms:session:face:fp-1");
        verify(redis).delete("wms:session:face:fp-2");
        verify(redis).delete("wms:session:user:face:7");
    }

    @Test
    void revokeAllSessionsMarksTheAccountRevokedAtNow() {
        store.revokeAllSessions(7L);

        verify(values).set(eq("wms:session:user:revokedAt:7"), anyString(), any());
    }

    @Test
    void isAllowedRejectsTokensIssuedBeforeTheRevocation() {
        when(values.get("wms:session:user:revokedAt:7")).thenReturn("1700000000");
        when(redis.hasKey(anyString())).thenReturn(false);

        Instant oldToken = Instant.ofEpochSecond(1699999999L);
        assertFalse(store.isAllowed("fp", false, 7L, oldToken));

        Instant newToken = Instant.ofEpochSecond(1700000001L);
        assertTrue(store.isAllowed("fp", false, 7L, newToken));
    }

    @Test
    void isAllowedWithoutRevocationMarkerFallsBackToSessionKey() {
        when(values.get("wms:session:user:revokedAt:7")).thenReturn(null);
        when(redis.hasKey("wms:session:revoked:fp")).thenReturn(false);

        assertTrue(store.isAllowed("fp", false, 7L, Instant.ofEpochSecond(1L)));
        verify(values).get("wms:session:user:revokedAt:7");
        verify(redis).hasKey("wms:session:revoked:fp");
    }
}
