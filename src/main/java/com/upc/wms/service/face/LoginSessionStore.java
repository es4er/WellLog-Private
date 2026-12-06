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
import java.util.Set;

@Component
public class LoginSessionStore {
    private static final String ACTIVE_FACE = "wms:session:face:";
    private static final String REVOKED_PASSWORD = "wms:session:revoked:";
    /** 每个账号当前有效的人脸会话指纹集合，用于「本人重录/撤销、管理员清除」时一次性吊销全部人脸会话 */
    private static final String USER_FACE_SESSIONS = "wms:session:user:face:";
    /** 每个账号的「全部会话吊销时间点」（epoch 秒），禁用/删除账号后拒绝其旧会话 */
    private static final String USER_SESSIONS_REVOKED_AT = "wms:session:user:revokedAt:";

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

    public void activateFaceSession(String signedToken, Long userId) {
        String fingerprint = fingerprint(signedToken);
        try {
            redis.opsForValue().set(ACTIVE_FACE + fingerprint, "1",
                    Duration.ofSeconds(JwtConstants.JWT_EXPIRE_TIME));
            if (userId != null) {
                // 按账号索引人脸会话，便于撤销模板时一次性吊销该账号的全部人脸会话。
                redis.opsForSet().add(USER_FACE_SESSIONS + userId, fingerprint);
                redis.expire(USER_FACE_SESSIONS + userId, Duration.ofSeconds(JwtConstants.JWT_EXPIRE_TIME));
            }
        } catch (DataAccessException e) {
            throw unavailable();
        }
    }

    /** 吊销某账号的全部人脸会话（本人重录/撤销、管理员清除时调用）。 */
    public void revokeAllFaceSessions(Long userId) {
        if (userId == null) {
            return;
        }
        try {
            Set<String> fingerprints = redis.opsForSet().members(USER_FACE_SESSIONS + userId);
            if (fingerprints != null) {
                for (String fingerprint : fingerprints) {
                    redis.delete(ACTIVE_FACE + fingerprint);
                }
            }
            redis.delete(USER_FACE_SESSIONS + userId);
        } catch (DataAccessException e) {
            throw unavailable();
        }
    }

    /** 吊销某账号的全部会话（人脸 + 密码），用于禁用/删除账号。 */
    public void revokeAllSessions(Long userId) {
        if (userId == null) {
            return;
        }
        revokeAllFaceSessions(userId);
        try {
            redis.opsForValue().set(USER_SESSIONS_REVOKED_AT + userId,
                    String.valueOf(Instant.now().getEpochSecond()),
                    Duration.ofSeconds(JwtConstants.JWT_EXPIRE_TIME));
        } catch (DataAccessException e) {
            throw unavailable();
        }
    }

    public boolean isAllowed(String fingerprint, boolean faceSession, Long userId, Instant issuedAt) {
        if (faceSession && !settings.enabled()) {
            return false;
        }
        try {
            if (isUserRevoked(userId, issuedAt)) {
                return false;
            }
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

    private boolean isUserRevoked(Long userId, Instant issuedAt) {
        if (userId == null) {
            return false;
        }
        String revokedAt = redis.opsForValue().get(USER_SESSIONS_REVOKED_AT + userId);
        if (revokedAt == null) {
            return false;
        }
        long revoked = Long.parseLong(revokedAt);
        long issued = issuedAt == null ? 0L : issuedAt.getEpochSecond();
        return issued <= revoked;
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
