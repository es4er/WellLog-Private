package com.upc.wms.mq;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.io.Serializable;

/**
 * 入库完成通知消息体（RabbitMQ 投递的 JSON 载荷）。
 * <p>
 * 仅使用简单类型（String/Long），避免 Java 时间类型带来的序列化兼容性问题，
 * 便于跨服务集成（如 ERP/MES）。
 */
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class InboundCompletedMessage implements Serializable {

    private static final long serialVersionUID = 1L;

    /** 消息唯一标识（UUID），消费端幂等去重的依据 */
    private String messageId;
    /** 入库单 ID */
    private Long inboundId;
    /** 入库单号，如 DEMO-IN-001 */
    private String inboundNo;
    /** 仓库 ID */
    private Long warehouseId;
    /** 关联收货单 ID */
    private Long receiptId;
    /** 入库执行人 */
    private Long operatedBy;
    /** 入库完成时间（ISO-8601 字符串） */
    private String inboundAt;
    /** 消息产生时间（epoch 毫秒） */
    private long occurredAt;
}
