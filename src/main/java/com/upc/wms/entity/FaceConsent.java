package com.upc.wms.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 人脸采集授权记录。
 * <p>
 * 每次录入/重录人脸时保存隐私说明版本、授权时间与用途；本人撤销或管理员清除时
 * 记录撤回时间。授权记录用于满足「展示后端记录的授权时间、说明版本」并可被审计，
 * 不保存照片与向量。
 */
@Data
@TableName("face_consent")
public class FaceConsent {
    @TableId(type = IdType.AUTO)
    private Long consentId;
    private Long userId;
    /** 隐私说明版本，如 1.0 */
    private String consentVersion;
    /** 采集用途 */
    private String purpose;
    /** 授权时间 */
    private LocalDateTime consentedAt;
    /** 撤回时间（null 表示未撤回） */
    private LocalDateTime revokedAt;
    /** 人脸登录自主开关：1=允许登录，0=暂停（模板仍保留，可恢复） */
    private Integer enabled;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
