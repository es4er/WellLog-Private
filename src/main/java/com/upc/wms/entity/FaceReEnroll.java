package com.upc.wms.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 人脸重录要求。
 * <p>
 * 管理员可要求某账号重新录入人脸（如原模板失效），填写原因；被要求用户下次
 * 进入系统时看到提示，成功重录后要求解除。每个账号同时最多一条生效要求。
 */
@Data
@TableName("face_re_enroll")
public class FaceReEnroll {
    @TableId(type = IdType.AUTO)
    private Long reEnrollId;
    private Long userId;
    /** 要求重录的原因 */
    private String reason;
    /** 状态：PENDING（待重录）/ DONE（已重录） */
    private String status;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
