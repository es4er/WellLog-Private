-- ============================================================
-- 人脸采集授权记录表
-- 保存隐私说明版本、授权时间、用途与撤回时间（仅元数据，不存照片/向量）
-- ============================================================

CREATE TABLE IF NOT EXISTS `face_consent` (
  `consent_id` bigint NOT NULL AUTO_INCREMENT COMMENT '授权记录ID',
  `user_id` bigint NOT NULL COMMENT '用户ID',
  `consent_version` varchar(20) NOT NULL COMMENT '隐私说明版本',
  `purpose` varchar(255) NOT NULL COMMENT '采集用途',
  `consented_at` datetime NOT NULL COMMENT '授权时间',
  `revoked_at` datetime DEFAULT NULL COMMENT '撤回时间（NULL=未撤回）',
  `enabled` tinyint NOT NULL DEFAULT 1 COMMENT '人脸登录自主开关：1=允许，0=暂停',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`consent_id`),
  UNIQUE KEY `uk_face_consent_user` (`user_id`),
  CONSTRAINT `fk_face_consent_user` FOREIGN KEY (`user_id`) REFERENCES `sys_user` (`user_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='人脸采集授权记录表（仅存元数据，不存照片与向量）';
