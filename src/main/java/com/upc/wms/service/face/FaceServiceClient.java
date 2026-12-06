package com.upc.wms.service.face;

import cn.hutool.crypto.digest.DigestUtil;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import java.io.IOException;
import java.net.http.HttpClient;
import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.List;
import java.util.function.Supplier;

@Component
public class FaceServiceClient {
    private static final String PROFILE_PATH = "/internal/face/profiles/{userId}";
    private final RestClient client;
    private final ObjectMapper mapper;

    public FaceServiceClient(FaceAuthSettings settings, ObjectMapper mapper) {
        HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(Duration.ofSeconds(12));
        client = RestClient.builder()
                .baseUrl(settings.serviceUrl())
                .defaultHeader("X-Face-Service-Key", settings.serviceKey())
                .requestFactory(factory)
                .build();
        this.mapper = mapper;
    }

    public Profile profile(SysUser user) {
        return exchange(() -> client.get().uri(PROFILE_PATH, profileId(user)).retrieve().body(Profile.class));
    }

    public Profile enroll(SysUser user, List<String> frames) {
        return exchange(() -> client.put().uri(PROFILE_PATH, profileId(user))
                .body(new Capture(frames)).retrieve().body(Profile.class));
    }

    public boolean matches(SysUser user, List<String> frames) {
        return exchange(() -> client.post().uri(PROFILE_PATH + "/verify", profileId(user))
                .body(new Capture(frames)).retrieve().body(Match.class)).matched();
    }

    public void delete(SysUser user) {
        exchange(() -> client.delete().uri(PROFILE_PATH, profileId(user)).retrieve().toBodilessEntity());
    }

    /** 删除账号后按 userId + createdAt 清理模板（用于清理任务重试，此时 SysUser 已被物理删除）。 */
    public void delete(long userId, String createdAt) {
        exchange(() -> client.delete().uri(PROFILE_PATH, profileId(userId, createdAt)).retrieve().toBodilessEntity());
    }

    /** 探测人脸服务是否可用（供服务状态接口与前端「重新检查」使用），任何异常均视为不可用。 */
    public boolean healthy() {
        try {
            Health health = client.get().uri("/health").retrieve().body(Health.class);
            return health != null && "ready".equals(health.status());
        } catch (RuntimeException e) {
            return false;
        }
    }

    private long profileId(SysUser user) {
        return profileId(user.getUserId(), user.getCreatedAt().toString());
    }

    private long profileId(long userId, String createdAt) {
        // A fresh account using a recycled database ID must not inherit the previous account's vector.
        String account = userId + ":" + createdAt;
        long id = ByteBuffer.wrap(DigestUtil.sha256(account)).getLong() & Long.MAX_VALUE;
        return Math.max(1L, id);
    }

    private <T> T exchange(Supplier<T> operation) {
        try {
            T result = operation.get();
            if (result == null) {
                throw unavailable();
            }
            return result;
        } catch (RestClientResponseException e) {
            if (e.getStatusCode().value() == 400) {
                throw new BusinessException(400, captureMessage(e.getResponseBodyAsByteArray()));
            }
            throw unavailable();
        } catch (RestClientException e) {
            throw unavailable();
        }
    }

    private String captureMessage(byte[] response) {
        try {
            String code = mapper.readTree(response).path("detail").asText();
            return switch (code) {
                case "FACE_NOT_FOUND" -> "未检测到人脸，请正对摄像头";
                case "FACE_MULTIPLE_FACES" -> "画面中只能有一张人脸";
                case "FACE_TOO_SMALL" -> "请靠近摄像头";
                case "FACE_CENTER_REQUIRED" -> "请正对摄像头拍摄正脸照片";
                case "FACE_TOO_DARK" -> "光线过暗，请调整到光线充足的环境";
                case "FACE_BLURRY" -> "画面模糊，请保持稳定并靠近摄像头";
                case "FACE_LIVENESS_FRAMES" -> "请保持摄像头开启并完成眨眼、张嘴动作";
                case "FACE_LIVENESS_BLINK" -> "未检测到眨眼，请眨一下眼睛后重试";
                case "FACE_LIVENESS_MOUTH" -> "未检测到张嘴，请张合一下嘴巴后重试";
                default -> "采集图像无效，请重新拍摄";
            };
        } catch (IOException e) {
            return "采集图像无效，请重新拍摄";
        }
    }

    private BusinessException unavailable() {
        return new BusinessException(503, "人脸识别服务暂不可用，请稍后重试或使用密码登录");
    }

    private record Capture(List<String> frames) {}

    private record Match(boolean matched) {}

    private record Health(String status, String model) {}

    public record Profile(boolean enrolled, String updatedAt) {}
}
