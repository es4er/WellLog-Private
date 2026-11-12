package com.upc.wms.service.face;

import com.upc.wms.common.BusinessException;
import org.springframework.dao.DataAccessException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;

@Component
public class FaceAuthState {
    private static final String PREFIX = "wms:face:";
    private static final Duration CHALLENGE_LIFETIME = Duration.ofSeconds(90);
    private static final DefaultRedisScript<Long> RATE_WINDOW = new DefaultRedisScript<>(
            "local n = redis.call('INCR', KEYS[1]); "
                    + "if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]); end; return n;",
            Long.class);

    private final StringRedisTemplate redis;

    public FaceAuthState(StringRedisTemplate redis) {
        this.redis = redis;
    }

    public Challenge create(String binding) {
        String challengeId = UUID.randomUUID().toString();
        String direction = ThreadLocalRandom.current().nextBoolean() ? "LEFT" : "RIGHT";
        try {
            redis.opsForValue().set(challengeKey(challengeId), binding + ":" + direction, CHALLENGE_LIFETIME);
        } catch (DataAccessException e) {
            throw unavailable();
        }
        return new Challenge(challengeId, direction, CHALLENGE_LIFETIME.toSeconds());
    }

    public String consume(String challengeId, String binding) {
        if (challengeId == null || !challengeId.matches("[0-9a-f-]{36}")) {
            throw invalidChallenge();
        }
        String value;
        try {
            value = redis.opsForValue().getAndDelete(challengeKey(challengeId));
        } catch (DataAccessException e) {
            throw unavailable();
        }
        if ((binding + ":LEFT").equals(value)) {
            return "LEFT";
        }
        if ((binding + ":RIGHT").equals(value)) {
            return "RIGHT";
        }
        throw invalidChallenge();
    }

    public void limit(String bucket, int maxPerMinute) {
        Long attempts;
        try {
            attempts = redis.execute(RATE_WINDOW, List.of(PREFIX + "rate:" + bucket), "60");
        } catch (DataAccessException e) {
            throw unavailable();
        }
        if (attempts == null) {
            throw unavailable();
        }
        if (attempts > maxPerMinute) {
            throw new BusinessException(429, "人脸操作过于频繁，请稍后重试");
        }
    }

    private String challengeKey(String challengeId) {
        return PREFIX + "challenge:" + challengeId;
    }

    private BusinessException invalidChallenge() {
        return new BusinessException(400, "人脸挑战已失效，请重新采集");
    }

    private BusinessException unavailable() {
        return new BusinessException(503, "人脸验证暂不可用，请稍后重试或使用密码登录");
    }

    public record Challenge(String challengeId, String direction, long expiresIn) {}
}
