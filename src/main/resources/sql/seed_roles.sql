-- 注册流程岗位补建（注册可选岗位，排除 ADMIN）
-- 幂等：已存在则仅更新角色名，不重复插入。
INSERT INTO sys_role (role_code, role_name, role_status) VALUES
('PMC', 'PMC计划员', 'ENABLED'),
('QUALITY', '质检员', 'ENABLED'),
('INVENTORY', '库存管理员', 'ENABLED'),
('WORKER', '生产工人', 'ENABLED')
ON DUPLICATE KEY UPDATE role_name = VALUES(role_name);
