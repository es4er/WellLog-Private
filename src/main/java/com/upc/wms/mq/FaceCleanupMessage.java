package com.upc.wms.mq;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.io.Serializable;

/**
 * 人脸模板清理任务消息体（RabbitMQ 投递的 JSON 载荷）。
 * <p>
 * 删除账号时若人脸识别服务不可用，模板无法同步删除，此时把「需要清理的账号」
 * 信息持久化到 MQ，待服务恢复后重试。账号物理删除后 {@code SysUser} 已不存在，
 * 因此消息只携带计算模板 ID 所需的最小信息（userId + createdAt），并保留
 * createdAt 的原始字符串形式，避免时区/格式转换引入偏差。
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class FaceCleanupMessage implements Serializable {

    private static final long serialVersionUID = 1L;

    /** 消息唯一标识（UUID），便于运维追踪 */
    private String messageId;
    /** 待清理人脸模板的账号 ID */
    private Long userId;
    /** 账号创建时间（ISO-8601 字符串），与 userId 共同定位模板 */
    private String createdAt;
    /** 消息产生时间（epoch 毫秒） */
    private long occurredAt;
}
