package com.upc.wms.service.face;

import cn.hutool.crypto.digest.DigestUtil;
import com.upc.wms.common.BusinessException;
import com.upc.wms.util.JwtConstants;
import io.jsonwebtoken.io.Decoders;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.Instant;

@Component
public class LoginSessionStore {
    private static final String ACTIVE_FACE = "wms:session:face:";
    private static final String REVOKED_PASSWORD = "wms:session:revoked:";
    private final StringRedisTemplate redis;
    private final FaceAuthSettings settings;

    public LoginSessionStore(StringRedisTemplate redis, FaceAuthSettings settings) {
        this.redis = redis;
        this.settings = settings;
    }

    public String fingerprint(String signedToken) {
        // Equivalent base64url spellings of the signature must share the revocation key.
        String signature = signedToken.substring(signedToken.lastIndexOf('.') + 1);
        return DigestUtil.sha256Hex(Decoders.BASE64URL.decode(signature));
    }

    public void activateFaceSession(String signedToken) {
        try {
            redis.opsForValue().set(ACTIVE_FACE + fingerprint(signedToken), "1",
                    Duration.ofSeconds(JwtConstants.JWT_EXPIRE_TIME));
        } catch (DataAccessException e) {
            throw unavailable();
        }
    }

    public boolean isAllowed(String fingerprint, boolean faceSession) {
        if (faceSession && !settings.enabled()) {
            return false;
        }
        try {
            if (faceSession) {
                return Boolean.TRUE.equals(redis.hasKey(ACTIVE_FACE + fingerprint));
            }
            return Boolean.FALSE.equals(redis.hasKey(REVOKED_PASSWORD + fingerprint));
        } catch (DataAccessException e) {
            if (faceSession || settings.enabled()) {
                throw unavailable();
            }
            // Preserve password-only deployments when the optional feature is disabled.
            return true;
        }
    }

    public void revoke(String fingerprint, boolean faceSession, Instant expiresAt) {
        try {
            if (faceSession) {
                redis.delete(ACTIVE_FACE + fingerprint);
                return;
            }
            Duration remaining = Duration.between(Instant.now(), expiresAt);
            if (!remaining.isNegative() && !remaining.isZero()) {
                redis.opsForValue().set(REVOKED_PASSWORD + fingerprint, "1", remaining);
            }
        } catch (DataAccessException e) {
            throw unavailable();
        }
    }

    private BusinessException unavailable() {
        return new BusinessException(503, "会话服务暂不可用，请稍后重试");
    }
}
