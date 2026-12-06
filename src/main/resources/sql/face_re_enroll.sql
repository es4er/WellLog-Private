-- ============================================================
-- 人脸重录要求表
-- 管理员要求某账号重新录入人脸，成功重录后解除
-- ============================================================

CREATE TABLE IF NOT EXISTS `face_re_enroll` (
  `re_enroll_id` bigint NOT NULL AUTO_INCREMENT COMMENT '重录要求ID',
  `user_id` bigint NOT NULL COMMENT '用户ID',
  `reason` varchar(255) NOT NULL COMMENT '要求重录原因',
  `status` varchar(20) NOT NULL DEFAULT 'PENDING' COMMENT '状态：PENDING/DONE',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`re_enroll_id`),
  UNIQUE KEY `uk_face_re_enroll_user` (`user_id`),
  CONSTRAINT `fk_face_re_enroll_user` FOREIGN KEY (`user_id`) REFERENCES `sys_user` (`user_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='人脸重录要求表';
