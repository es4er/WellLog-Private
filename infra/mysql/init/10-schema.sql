-- WellLog WMS base schema for the local demo database.
-- Tables are ordered by their foreign-key dependencies.
-- Initial demo records are loaded by 90-demo-seed.sql.

SET NAMES utf8mb4;

CREATE TABLE `agent_execution_log` (
  `id` bigint NOT NULL AUTO_INCREMENT COMMENT '主键',
  `task_id` bigint NOT NULL COMMENT '所属智能体任务',
  `step_id` bigint DEFAULT NULL COMMENT '所属步骤',
  `agent_name` varchar(64) DEFAULT NULL COMMENT '智能体名称',
  `log_type` varchar(32) DEFAULT NULL COMMENT '日志类型 INFO/WARN/ERROR/DECISION/SERVICE_CALL',
  `content` varchar(1000) DEFAULT NULL COMMENT '日志内容',
  `created_at` datetime DEFAULT NULL COMMENT '创建时间',
  PRIMARY KEY (`id`),
  KEY `idx_agent_log_task` (`task_id`),
  KEY `idx_agent_log_step` (`step_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='智能体执行日志表';

CREATE TABLE `agent_status_snapshot` (
  `id` bigint NOT NULL AUTO_INCREMENT COMMENT '主键',
  `agent_name` varchar(64) NOT NULL COMMENT '智能体名称',
  `agent_label` varchar(64) DEFAULT NULL COMMENT '智能体中文名称',
  `status` varchar(32) NOT NULL COMMENT '状态 IDLE/RUNNING/SUCCESS/FAILED/WAITING',
  `current_task_id` bigint DEFAULT NULL COMMENT '当前任务',
  `total_task_count` int DEFAULT '0' COMMENT '累计任务数',
  `success_count` int DEFAULT '0' COMMENT '成功数',
  `failed_count` int DEFAULT '0' COMMENT '失败数',
  `avg_duration_ms` bigint DEFAULT '0' COMMENT '平均耗时(毫秒)',
  `last_active_time` datetime DEFAULT NULL COMMENT '最近活跃时间',
  `updated_at` datetime DEFAULT NULL COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_agent_status_name` (`agent_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='智能体状态快照表';

CREATE TABLE `agent_task` (
  `id` bigint NOT NULL AUTO_INCREMENT COMMENT '主键',
  `task_no` varchar(64) NOT NULL COMMENT '智能体任务编号，如 AT202607070001',
  `task_type` varchar(64) NOT NULL COMMENT '任务类型，如 RECEIPT_INSPECTION_INBOUND',
  `business_no` varchar(64) DEFAULT NULL COMMENT '关联业务单号',
  `task_name` varchar(128) DEFAULT NULL COMMENT '任务名称',
  `status` varchar(32) NOT NULL COMMENT '任务状态 WAITING/RUNNING/SUCCESS/FAILED/MANUAL_REQUIRED',
  `current_agent` varchar(64) DEFAULT NULL COMMENT '当前执行到的智能体',
  `created_by` bigint DEFAULT NULL COMMENT '发起人',
  `start_time` datetime DEFAULT NULL COMMENT '开始时间',
  `end_time` datetime DEFAULT NULL COMMENT '结束时间',
  `error_message` varchar(500) DEFAULT NULL COMMENT '失败原因',
  `created_at` datetime DEFAULT NULL COMMENT '创建时间',
  `updated_at` datetime DEFAULT NULL COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_agent_task_no` (`task_no`),
  KEY `idx_agent_task_business` (`business_no`),
  KEY `idx_agent_task_type` (`task_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='智能体任务主表';

CREATE TABLE `agent_task_step` (
  `id` bigint NOT NULL AUTO_INCREMENT COMMENT '主键',
  `task_id` bigint NOT NULL COMMENT '所属智能体任务',
  `step_no` int NOT NULL COMMENT '步骤顺序',
  `agent_name` varchar(64) NOT NULL COMMENT '执行该步骤的智能体名称',
  `step_name` varchar(128) DEFAULT NULL COMMENT '步骤名称',
  `status` varchar(32) NOT NULL COMMENT '步骤状态 RUNNING/SUCCESS/FAILED/SKIPPED/MANUAL_REQUIRED',
  `input_data` text COMMENT '输入参数 JSON',
  `output_data` text COMMENT '输出结果 JSON',
  `next_agent` varchar(64) DEFAULT NULL COMMENT '下一步智能体',
  `start_time` datetime DEFAULT NULL COMMENT '开始时间',
  `end_time` datetime DEFAULT NULL COMMENT '结束时间',
  `duration_ms` bigint DEFAULT NULL COMMENT '执行耗时(毫秒)',
  `error_message` varchar(500) DEFAULT NULL COMMENT '失败原因',
  `created_at` datetime DEFAULT NULL COMMENT '创建时间',
  `updated_at` datetime DEFAULT NULL COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_agent_step_task` (`task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='智能体任务步骤表';

CREATE TABLE `wh_warehouse` (
  `warehouse_id` bigint NOT NULL AUTO_INCREMENT COMMENT '仓库ID',
  `warehouse_code` varchar(50) NOT NULL COMMENT '仓库编码',
  `warehouse_name` varchar(100) NOT NULL COMMENT '仓库名称',
  `warehouse_type` varchar(30) NOT NULL DEFAULT 'MAIN' COMMENT '仓库类型：MAIN/QUALITY/RETURN/LINE',
  `address` varchar(255) DEFAULT NULL COMMENT '地址',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  PRIMARY KEY (`warehouse_id`),
  UNIQUE KEY `uk_wh_warehouse_code` (`warehouse_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='仓库表';

CREATE TABLE `wh_zone` (
  `zone_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库区ID',
  `warehouse_id` bigint NOT NULL COMMENT '所属仓库',
  `zone_code` varchar(50) NOT NULL COMMENT '库区编码',
  `zone_name` varchar(100) NOT NULL COMMENT '库区名称',
  `zone_type` varchar(30) NOT NULL DEFAULT 'NORMAL' COMMENT '库区类型：NORMAL/QUALITY/FROZEN/HAZARD',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  `rack_count` int DEFAULT NULL,
  `shelf_count` int DEFAULT NULL,
  PRIMARY KEY (`zone_id`),
  UNIQUE KEY `uk_wh_zone_code` (`warehouse_id`,`zone_code`),
  KEY `idx_wh_zone_warehouse` (`warehouse_id`),
  CONSTRAINT `fk_zone_warehouse` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库区表';

CREATE TABLE `wh_location` (
  `location_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库位ID',
  `zone_id` bigint NOT NULL COMMENT '所属库区',
  `location_code` varchar(80) NOT NULL COMMENT '库位编码',
  `location_name` varchar(100) DEFAULT NULL COMMENT '库位名称',
  `capacity_qty` decimal(18,3) DEFAULT NULL COMMENT '容量数量',
  `capacity_weight` decimal(18,3) DEFAULT NULL COMMENT '容量重量',
  `capacity_volume` decimal(18,3) DEFAULT NULL COMMENT '容量体积',
  `location_status` varchar(20) NOT NULL DEFAULT 'AVAILABLE' COMMENT '库位状态：AVAILABLE/FROZEN/DISABLED/MAINTAIN',
  `rfid_reader_code` varchar(80) DEFAULT NULL COMMENT 'RFID读写器编码预留',
  `electronic_label_code` varchar(80) DEFAULT NULL COMMENT '电子标签编码预留',
  PRIMARY KEY (`location_id`),
  UNIQUE KEY `uk_wh_location_code` (`location_code`),
  KEY `idx_wh_location_zone_status` (`zone_id`,`location_status`),
  CONSTRAINT `fk_location_zone` FOREIGN KEY (`zone_id`) REFERENCES `wh_zone` (`zone_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库位表，支持容量、状态、电子标签和RFID扩展';

CREATE TABLE `agv_task` (
  `agv_task_id` bigint NOT NULL AUTO_INCREMENT COMMENT 'AGV任务ID',
  `agv_task_no` varchar(80) NOT NULL COMMENT 'AGV任务号',
  `source_doc_type` varchar(40) NOT NULL COMMENT '来源单据类型',
  `source_doc_id` bigint NOT NULL COMMENT '来源单据ID',
  `from_location_id` bigint DEFAULT NULL COMMENT '起点库位',
  `to_location_id` bigint DEFAULT NULL COMMENT '终点库位',
  `task_status` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '任务状态',
  `dispatched_at` datetime DEFAULT NULL COMMENT '下发时间',
  `completed_at` datetime DEFAULT NULL COMMENT '完成时间',
  PRIMARY KEY (`agv_task_id`),
  UNIQUE KEY `uk_agv_task_no` (`agv_task_no`),
  KEY `idx_agv_source` (`source_doc_type`,`source_doc_id`),
  KEY `fk_agv_from_location` (`from_location_id`),
  KEY `fk_agv_to_location` (`to_location_id`),
  CONSTRAINT `fk_agv_from_location` FOREIGN KEY (`from_location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_agv_to_location` FOREIGN KEY (`to_location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='AGV调度任务表';

CREATE TABLE `barcode_label` (
  `barcode_id` bigint NOT NULL AUTO_INCREMENT COMMENT '条码/二维码ID',
  `barcode_value` varchar(150) NOT NULL COMMENT '码值',
  `code_type` varchar(30) NOT NULL DEFAULT 'BARCODE' COMMENT '编码类型：BARCODE/QRCODE',
  `bind_type` varchar(30) NOT NULL COMMENT '绑定对象：ITEM/BATCH/LOCATION/ORDER',
  `bind_id` bigint NOT NULL COMMENT '绑定对象ID',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`barcode_id`),
  UNIQUE KEY `uk_barcode_value` (`barcode_value`),
  KEY `idx_barcode_bind` (`bind_type`,`bind_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='条码二维码标签表，支持PDA扫码';

CREATE TABLE `md_item_category` (
  `category_id` bigint NOT NULL AUTO_INCREMENT COMMENT '物料分类ID',
  `parent_id` bigint DEFAULT NULL COMMENT '父分类ID',
  `category_code` varchar(50) NOT NULL COMMENT '分类编码',
  `category_name` varchar(100) NOT NULL COMMENT '分类名称',
  PRIMARY KEY (`category_id`),
  UNIQUE KEY `uk_md_item_category_code` (`category_code`),
  KEY `idx_md_item_category_parent` (`parent_id`),
  CONSTRAINT `fk_item_category_parent` FOREIGN KEY (`parent_id`) REFERENCES `md_item_category` (`category_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='物料分类表';

CREATE TABLE `md_uom` (
  `uom_id` bigint NOT NULL AUTO_INCREMENT COMMENT '计量单位ID',
  `uom_code` varchar(30) NOT NULL COMMENT '单位编码',
  `uom_name` varchar(50) NOT NULL COMMENT '单位名称',
  `precision_scale` int NOT NULL DEFAULT '3' COMMENT '数量精度',
  PRIMARY KEY (`uom_id`),
  UNIQUE KEY `uk_md_uom_code` (`uom_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='计量单位表';

CREATE TABLE `md_item` (
  `item_id` bigint NOT NULL AUTO_INCREMENT COMMENT '物料ID',
  `item_code` varchar(80) NOT NULL COMMENT '物料编码',
  `item_name` varchar(150) NOT NULL COMMENT '物料名称',
  `category_id` bigint NOT NULL COMMENT '物料分类ID',
  `uom_id` bigint NOT NULL COMMENT '主计量单位',
  `spec_model` varchar(200) DEFAULT NULL COMMENT '规格型号',
  `item_type` varchar(30) NOT NULL DEFAULT 'MATERIAL' COMMENT '物料类型：MATERIAL/PART/EQUIPMENT/FINISHED',
  `batch_control_flag` tinyint NOT NULL DEFAULT '1' COMMENT '是否批次管理',
  `serial_control_flag` tinyint NOT NULL DEFAULT '0' COMMENT '是否序列号管理',
  `shelf_life_days` int DEFAULT NULL COMMENT '保质期天数',
  `standard_cost` decimal(18,4) DEFAULT NULL COMMENT '标准单位成本',
  `special_storage_req` varchar(255) DEFAULT NULL COMMENT '特殊存储要求',
  `erp_item_code` varchar(80) DEFAULT NULL COMMENT 'ERP物料编码',
  `mes_item_code` varchar(80) DEFAULT NULL COMMENT 'MES物料编码',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  PRIMARY KEY (`item_id`),
  UNIQUE KEY `uk_md_item_code` (`item_code`),
  KEY `idx_md_item_category` (`category_id`),
  KEY `idx_md_item_erp` (`erp_item_code`),
  KEY `fk_item_uom` (`uom_id`),
  CONSTRAINT `fk_item_category` FOREIGN KEY (`category_id`) REFERENCES `md_item_category` (`category_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_item_uom` FOREIGN KEY (`uom_id`) REFERENCES `md_uom` (`uom_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库品/物料表，覆盖测井装备原料、零部件、设备、成品和备件';

CREATE TABLE `md_supplier` (
  `supplier_id` bigint NOT NULL AUTO_INCREMENT COMMENT '供应商ID',
  `supplier_code` varchar(50) NOT NULL COMMENT '供应商编码',
  `supplier_name` varchar(150) NOT NULL COMMENT '供应商名称',
  `contact_name` varchar(80) DEFAULT NULL COMMENT '联系人',
  `contact_phone` varchar(30) DEFAULT NULL COMMENT '联系电话',
  `erp_supplier_code` varchar(80) DEFAULT NULL COMMENT 'ERP供应商编码',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  PRIMARY KEY (`supplier_id`),
  UNIQUE KEY `uk_md_supplier_code` (`supplier_code`),
  KEY `idx_md_supplier_erp` (`erp_supplier_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='供应商主数据表';

CREATE TABLE `md_batch` (
  `batch_id` bigint NOT NULL AUTO_INCREMENT COMMENT '批次ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_no` varchar(80) NOT NULL COMMENT '批次号',
  `supplier_id` bigint DEFAULT NULL COMMENT '供应商ID',
  `manufacture_date` date DEFAULT NULL COMMENT '生产日期',
  `expire_date` date DEFAULT NULL COMMENT '失效日期',
  `quality_status` varchar(30) NOT NULL DEFAULT 'PENDING_INSPECTION' COMMENT '质量状态',
  `trace_code` varchar(120) DEFAULT NULL COMMENT '追溯码',
  PRIMARY KEY (`batch_id`),
  UNIQUE KEY `uk_md_batch_item_no` (`item_id`,`batch_no`),
  KEY `idx_md_batch_supplier` (`supplier_id`),
  KEY `idx_md_batch_trace` (`trace_code`),
  CONSTRAINT `fk_batch_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_batch_supplier` FOREIGN KEY (`supplier_id`) REFERENCES `md_supplier` (`supplier_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='物料批次表';

CREATE TABLE `sys_user` (
  `user_id` bigint NOT NULL AUTO_INCREMENT COMMENT '用户ID',
  `user_code` varchar(50) NOT NULL COMMENT '用户编码/工号',
  `user_name` varchar(100) NOT NULL COMMENT '用户姓名',
  `password_hash` varchar(255) NOT NULL COMMENT '密码哈希',
  `phone` varchar(30) DEFAULT NULL COMMENT '手机号',
  `email` varchar(100) DEFAULT NULL COMMENT '邮箱',
  `dept_name` varchar(100) DEFAULT NULL COMMENT '部门名称',
  `user_status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态：ENABLED/DISABLED',
  `last_login_at` datetime DEFAULT NULL COMMENT '最后登录时间',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  `deleted_flag` tinyint NOT NULL DEFAULT '0' COMMENT '逻辑删除标识',
  `version` int NOT NULL DEFAULT '0' COMMENT '乐观锁版本',
  PRIMARY KEY (`user_id`),
  UNIQUE KEY `uk_sys_user_code` (`user_code`),
  KEY `idx_sys_user_status` (`user_status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统用户表，覆盖PMC计划员、仓管员、质检员、库存管理员等岗位';

CREATE TABLE `int_system` (
  `system_id` bigint NOT NULL AUTO_INCREMENT COMMENT '外部系统ID',
  `system_code` varchar(50) NOT NULL COMMENT '系统编码：ERP/MES/PLM/SCM',
  `system_name` varchar(100) NOT NULL COMMENT '系统名称',
  `endpoint_url` varchar(255) DEFAULT NULL COMMENT '接口地址',
  `auth_type` varchar(30) DEFAULT NULL COMMENT '认证方式',
  `enabled_flag` tinyint NOT NULL DEFAULT '1' COMMENT '是否启用',
  PRIMARY KEY (`system_id`),
  UNIQUE KEY `uk_int_system_code` (`system_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='外部集成系统表';

CREATE TABLE `rec_receipt_order` (
  `receipt_id` bigint NOT NULL AUTO_INCREMENT COMMENT '收货单ID',
  `receipt_no` varchar(80) NOT NULL COMMENT '收货单号',
  `supplier_id` bigint NOT NULL COMMENT '供应商ID',
  `warehouse_id` bigint NOT NULL COMMENT '收货仓库',
  `source_system_id` bigint DEFAULT NULL COMMENT '来源系统',
  `erp_po_no` varchar(80) DEFAULT NULL COMMENT 'ERP采购订单号',
  `arrived_at` datetime NOT NULL COMMENT '到货时间',
  `received_by` bigint DEFAULT NULL COMMENT '收货人',
  `receipt_status` varchar(30) NOT NULL DEFAULT 'PENDING_INSPECTION' COMMENT '收货状态',
  `remark` varchar(255) DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (`receipt_id`),
  UNIQUE KEY `uk_receipt_no` (`receipt_no`),
  KEY `idx_receipt_supplier_status` (`supplier_id`,`receipt_status`),
  KEY `idx_receipt_erp_po` (`erp_po_no`),
  KEY `fk_receipt_warehouse` (`warehouse_id`),
  KEY `fk_receipt_system` (`source_system_id`),
  KEY `fk_receipt_received_by` (`received_by`),
  CONSTRAINT `fk_receipt_received_by` FOREIGN KEY (`received_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_receipt_supplier` FOREIGN KEY (`supplier_id`) REFERENCES `md_supplier` (`supplier_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_receipt_system` FOREIGN KEY (`source_system_id`) REFERENCES `int_system` (`system_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_receipt_warehouse` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='收货单表';

CREATE TABLE `qua_inspection_order` (
  `inspection_id` bigint NOT NULL AUTO_INCREMENT COMMENT '质检单ID',
  `inspection_no` varchar(80) NOT NULL COMMENT '质检单号',
  `receipt_id` bigint NOT NULL COMMENT '来源收货单',
  `inspected_by` bigint DEFAULT NULL COMMENT '质检员',
  `inspected_at` datetime DEFAULT NULL COMMENT '质检时间',
  `inspection_result` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '质检结论',
  `inspection_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '质检单状态',
  PRIMARY KEY (`inspection_id`),
  UNIQUE KEY `uk_inspection_no` (`inspection_no`),
  KEY `idx_inspection_receipt` (`receipt_id`),
  KEY `fk_inspection_user` (`inspected_by`),
  CONSTRAINT `fk_inspection_receipt` FOREIGN KEY (`receipt_id`) REFERENCES `rec_receipt_order` (`receipt_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inspection_user` FOREIGN KEY (`inspected_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='质检单表';

CREATE TABLE `rec_receipt_line` (
  `receipt_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '收货明细ID',
  `receipt_id` bigint NOT NULL COMMENT '收货单ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `received_qty` decimal(18,3) NOT NULL COMMENT '收货数量',
  `inspected_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '已检数量',
  `line_status` varchar(30) NOT NULL DEFAULT 'PENDING_INSPECTION' COMMENT '明细状态',
  PRIMARY KEY (`receipt_line_id`),
  KEY `idx_receipt_line_receipt` (`receipt_id`),
  KEY `idx_receipt_line_item_batch` (`item_id`,`batch_id`),
  KEY `fk_receipt_line_batch` (`batch_id`),
  CONSTRAINT `fk_receipt_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_receipt_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_receipt_line_receipt` FOREIGN KEY (`receipt_id`) REFERENCES `rec_receipt_order` (`receipt_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='收货明细表';

CREATE TABLE `qua_inspection_line` (
  `inspection_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '质检明细ID',
  `inspection_id` bigint NOT NULL COMMENT '质检单ID',
  `receipt_line_id` bigint NOT NULL COMMENT '收货明细ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `inspected_qty` decimal(18,3) NOT NULL COMMENT '检验数量',
  `qualified_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '合格数量',
  `unqualified_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '不合格数量',
  `line_result` varchar(30) NOT NULL COMMENT '明细结论',
  PRIMARY KEY (`inspection_line_id`),
  KEY `idx_inspection_line_order` (`inspection_id`),
  KEY `idx_inspection_line_batch` (`batch_id`),
  KEY `fk_inspection_line_receipt_line` (`receipt_line_id`),
  KEY `fk_inspection_line_item` (`item_id`),
  CONSTRAINT `fk_inspection_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inspection_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inspection_line_order` FOREIGN KEY (`inspection_id`) REFERENCES `qua_inspection_order` (`inspection_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inspection_line_receipt_line` FOREIGN KEY (`receipt_line_id`) REFERENCES `rec_receipt_line` (`receipt_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='质检明细表';

CREATE TABLE `in_inbound_order` (
  `inbound_id` bigint NOT NULL AUTO_INCREMENT COMMENT '入库单ID',
  `inbound_no` varchar(80) NOT NULL COMMENT '入库单号',
  `receipt_id` bigint DEFAULT NULL COMMENT '来源收货单',
  `inbound_type` varchar(30) NOT NULL DEFAULT 'PURCHASE' COMMENT '入库类型',
  `warehouse_id` bigint NOT NULL COMMENT '入库仓库',
  `inbound_by` bigint DEFAULT NULL COMMENT '入库人',
  `inbound_at` datetime DEFAULT NULL COMMENT '入库时间',
  `inbound_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '入库状态',
  PRIMARY KEY (`inbound_id`),
  UNIQUE KEY `uk_inbound_no` (`inbound_no`),
  KEY `idx_inbound_receipt` (`receipt_id`),
  KEY `idx_inbound_status_time` (`inbound_status`,`inbound_at`),
  KEY `fk_inbound_warehouse` (`warehouse_id`),
  KEY `fk_inbound_user` (`inbound_by`),
  CONSTRAINT `fk_inbound_receipt` FOREIGN KEY (`receipt_id`) REFERENCES `rec_receipt_order` (`receipt_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_user` FOREIGN KEY (`inbound_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_warehouse` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='入库单表';

CREATE TABLE `in_inbound_line` (
  `inbound_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '入库明细ID',
  `inbound_id` bigint NOT NULL COMMENT '入库单ID',
  `inspection_line_id` bigint DEFAULT NULL COMMENT '来源质检明细',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `location_id` bigint NOT NULL COMMENT '目标库位',
  `inbound_qty` decimal(18,3) NOT NULL COMMENT '入库数量',
  PRIMARY KEY (`inbound_line_id`),
  KEY `idx_inbound_line_order` (`inbound_id`),
  KEY `idx_inbound_line_item_batch_loc` (`item_id`,`batch_id`,`location_id`),
  KEY `fk_inbound_line_inspection` (`inspection_line_id`),
  KEY `fk_inbound_line_batch` (`batch_id`),
  KEY `fk_inbound_line_location` (`location_id`),
  CONSTRAINT `fk_inbound_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_line_inspection` FOREIGN KEY (`inspection_line_id`) REFERENCES `qua_inspection_line` (`inspection_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_line_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inbound_line_order` FOREIGN KEY (`inbound_id`) REFERENCES `in_inbound_order` (`inbound_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='入库明细表';

CREATE TABLE `int_integration_message` (
  `message_id` bigint NOT NULL AUTO_INCREMENT COMMENT '集成消息ID',
  `system_id` bigint NOT NULL COMMENT '外部系统ID',
  `direction` varchar(10) NOT NULL COMMENT '方向：IN/OUT',
  `message_type` varchar(80) NOT NULL COMMENT '消息类型',
  `business_key` varchar(120) DEFAULT NULL COMMENT '业务键',
  `payload_json` json NOT NULL COMMENT '消息体',
  `process_status` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '处理状态',
  `retry_count` int NOT NULL DEFAULT '0' COMMENT '重试次数',
  `error_message` varchar(500) DEFAULT NULL COMMENT '错误信息',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `processed_at` datetime DEFAULT NULL COMMENT '处理时间',
  PRIMARY KEY (`message_id`),
  KEY `idx_int_msg_status` (`process_status`,`created_at`),
  KEY `idx_int_msg_business` (`message_type`,`business_key`),
  KEY `fk_int_msg_system` (`system_id`),
  CONSTRAINT `fk_int_msg_system` FOREIGN KEY (`system_id`) REFERENCES `int_system` (`system_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='ERP/MES接口消息表，支持幂等、重试和问题追踪';

CREATE TABLE `inv_inventory` (
  `inventory_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库存ID',
  `warehouse_id` bigint NOT NULL COMMENT '仓库ID',
  `location_id` bigint NOT NULL COMMENT '库位ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `onhand_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '账面库存数量',
  `available_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '可用数量',
  `reserved_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '预留数量',
  `frozen_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '冻结数量',
  `inventory_status` varchar(30) NOT NULL DEFAULT 'AVAILABLE' COMMENT '库存状态',
  `last_txn_at` datetime DEFAULT NULL COMMENT '最后变更时间',
  `version` int NOT NULL DEFAULT '0' COMMENT '乐观锁版本',
  PRIMARY KEY (`inventory_id`),
  UNIQUE KEY `uk_inventory_unique` (`warehouse_id`,`location_id`,`item_id`,`batch_id`),
  UNIQUE KEY `uk_location_item_batch` (`location_id`,`item_id`,`batch_id`),
  KEY `idx_inventory_item_batch_status` (`item_id`,`batch_id`,`inventory_status`),
  KEY `idx_inventory_location_status` (`location_id`,`inventory_status`),
  KEY `fk_inventory_batch` (`batch_id`),
  CONSTRAINT `fk_inventory_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inventory_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inventory_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_inventory_warehouse` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存余额表，同一仓库、库位、物料、批次唯一';

CREATE TABLE `inv_stocktake_order` (
  `stocktake_id` bigint NOT NULL AUTO_INCREMENT COMMENT '盘点单ID',
  `stocktake_no` varchar(80) NOT NULL COMMENT '盘点单号',
  `warehouse_id` bigint NOT NULL COMMENT '盘点仓库',
  `stocktake_scope` varchar(200) DEFAULT NULL COMMENT '盘点范围描述',
  `stocktake_type` varchar(30) NOT NULL DEFAULT 'CYCLE' COMMENT '盘点类型：CYCLE/FULL',
  `stocktake_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '盘点状态',
  `created_by` bigint DEFAULT NULL COMMENT '创建人',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `executor` bigint DEFAULT NULL COMMENT '执行人用户ID',
  `executor_at` datetime DEFAULT NULL COMMENT '执行时间',
  `reviewer` bigint DEFAULT NULL COMMENT '审核人用户ID',
  `reviewed_at` datetime DEFAULT NULL COMMENT '审核时间',
  `notes` varchar(500) DEFAULT NULL COMMENT '备注',
  PRIMARY KEY (`stocktake_id`),
  UNIQUE KEY `uk_stocktake_no` (`stocktake_no`),
  KEY `idx_stocktake_wh_status` (`warehouse_id`,`stocktake_status`),
  KEY `fk_stocktake_created_by` (`created_by`),
  KEY `idx_stocktake_executor` (`executor`),
  KEY `idx_stocktake_reviewer` (`reviewer`),
  CONSTRAINT `fk_stocktake_created_by` FOREIGN KEY (`created_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_stocktake_executor` FOREIGN KEY (`executor`) REFERENCES `sys_user` (`user_id`),
  CONSTRAINT `fk_stocktake_reviewer` FOREIGN KEY (`reviewer`) REFERENCES `sys_user` (`user_id`),
  CONSTRAINT `fk_stocktake_wh` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存盘点单表';

CREATE TABLE `inv_adjustment_order` (
  `adjustment_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库存调整单ID',
  `adjustment_no` varchar(80) NOT NULL COMMENT '调整单号',
  `stocktake_id` bigint DEFAULT NULL COMMENT '来源盘点单',
  `adjustment_reason` varchar(255) NOT NULL COMMENT '调整原因',
  `adjustment_status` varchar(30) NOT NULL DEFAULT 'PENDING_APPROVAL' COMMENT '调整状态',
  `created_by` bigint DEFAULT NULL COMMENT '创建人用户ID',
  `approved_by` bigint DEFAULT NULL COMMENT '审核人',
  `approved_at` datetime DEFAULT NULL COMMENT '审核时间',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`adjustment_id`),
  UNIQUE KEY `uk_adjustment_no` (`adjustment_no`),
  KEY `idx_adjustment_stocktake` (`stocktake_id`),
  KEY `fk_adjustment_approved_by` (`approved_by`),
  KEY `idx_adjustment_created_by` (`created_by`),
  CONSTRAINT `fk_adjustment_approved_by` FOREIGN KEY (`approved_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_adjustment_stocktake` FOREIGN KEY (`stocktake_id`) REFERENCES `inv_stocktake_order` (`stocktake_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存调整单表';

CREATE TABLE `inv_adjustment_line` (
  `adjustment_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库存调整明细ID',
  `adjustment_id` bigint NOT NULL COMMENT '调整单ID',
  `inventory_id` bigint NOT NULL COMMENT '库存ID',
  `before_qty` decimal(18,3) NOT NULL COMMENT '调整前数量',
  `after_qty` decimal(18,3) NOT NULL COMMENT '调整后数量',
  `adjustment_qty` decimal(18,3) NOT NULL COMMENT '调整数量',
  PRIMARY KEY (`adjustment_line_id`),
  KEY `idx_adjustment_line_order` (`adjustment_id`),
  KEY `fk_adjustment_line_inventory` (`inventory_id`),
  CONSTRAINT `fk_adjustment_line_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_adjustment_line_order` FOREIGN KEY (`adjustment_id`) REFERENCES `inv_adjustment_order` (`adjustment_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存调整明细表';

CREATE TABLE `inv_safety_stock_rule` (
  `rule_id` bigint NOT NULL AUTO_INCREMENT COMMENT '安全库存规则ID',
  `warehouse_id` bigint NOT NULL COMMENT '仓库ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `min_qty` decimal(18,3) NOT NULL COMMENT '最低库存',
  `max_qty` decimal(18,3) DEFAULT NULL COMMENT '最高库存',
  `reorder_qty` decimal(18,3) DEFAULT NULL COMMENT '建议补货数量',
  `enabled_flag` tinyint NOT NULL DEFAULT '1' COMMENT '启用标识',
  PRIMARY KEY (`rule_id`),
  UNIQUE KEY `uk_safety_rule` (`warehouse_id`,`item_id`),
  KEY `fk_safety_item` (`item_id`),
  CONSTRAINT `fk_safety_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_safety_wh` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='安全库存规则表';

CREATE TABLE `inv_alert_record` (
  `alert_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库存预警ID',
  `rule_id` bigint DEFAULT NULL COMMENT '安全库存规则ID',
  `warehouse_id` bigint NOT NULL COMMENT '仓库ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `alert_type` varchar(30) NOT NULL COMMENT '预警类型：LOW/HIGH/EXPIRE',
  `alert_qty` decimal(18,3) DEFAULT NULL COMMENT '触发数量',
  `alert_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '预警状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`alert_id`),
  KEY `idx_alert_item_status` (`item_id`,`alert_status`),
  KEY `fk_alert_rule` (`rule_id`),
  KEY `fk_alert_wh` (`warehouse_id`),
  CONSTRAINT `fk_alert_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_alert_rule` FOREIGN KEY (`rule_id`) REFERENCES `inv_safety_stock_rule` (`rule_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_alert_wh` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存预警记录表';

CREATE TABLE `inv_freeze_record` (
  `freeze_id` bigint NOT NULL AUTO_INCREMENT COMMENT '冻结解冻记录ID',
  `freeze_no` varchar(80) NOT NULL COMMENT '冻结单号',
  `inventory_id` bigint NOT NULL COMMENT '库存ID',
  `freeze_type` varchar(20) NOT NULL COMMENT '操作类型：FREEZE/UNFREEZE',
  `freeze_qty` decimal(18,3) NOT NULL COMMENT '冻结或解冻数量',
  `reason` varchar(255) NOT NULL COMMENT '原因',
  `operated_by` bigint DEFAULT NULL COMMENT '操作人',
  `operated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
  PRIMARY KEY (`freeze_id`),
  UNIQUE KEY `uk_freeze_no` (`freeze_no`),
  KEY `idx_freeze_inventory_time` (`inventory_id`,`operated_at`),
  KEY `fk_freeze_user` (`operated_by`),
  CONSTRAINT `fk_freeze_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_freeze_user` FOREIGN KEY (`operated_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存冻结解冻记录表';

CREATE TABLE `inv_stocktake_line` (
  `stocktake_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '盘点明细ID',
  `stocktake_id` bigint NOT NULL COMMENT '盘点单ID',
  `inventory_id` bigint NOT NULL COMMENT '库存ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `location_id` bigint NOT NULL COMMENT '库位ID',
  `book_qty` decimal(18,3) NOT NULL COMMENT '账面数量',
  `counted_qty` decimal(18,3) DEFAULT NULL COMMENT '实盘数量',
  `difference_qty` decimal(18,3) DEFAULT NULL COMMENT '差异数量',
  `line_status` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '明细状态',
  PRIMARY KEY (`stocktake_line_id`),
  KEY `idx_stocktake_line_order` (`stocktake_id`),
  KEY `idx_stocktake_line_inventory` (`inventory_id`),
  KEY `fk_stocktake_line_item` (`item_id`),
  KEY `fk_stocktake_line_batch` (`batch_id`),
  KEY `fk_stocktake_line_location` (`location_id`),
  CONSTRAINT `fk_stocktake_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_stocktake_line_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_stocktake_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_stocktake_line_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_stocktake_line_order` FOREIGN KEY (`stocktake_id`) REFERENCES `inv_stocktake_order` (`stocktake_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存盘点明细表';

CREATE TABLE `inv_stocktake_difference` (
  `difference_id` bigint NOT NULL AUTO_INCREMENT COMMENT '盘点差异ID',
  `stocktake_line_id` bigint NOT NULL COMMENT '盘点明细ID',
  `difference_type` varchar(30) NOT NULL COMMENT '差异类型：GAIN/LOSS',
  `difference_qty` decimal(18,3) NOT NULL COMMENT '差异数量',
  `reason_code` varchar(50) DEFAULT NULL COMMENT '差异原因编码',
  `confirm_status` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '确认状态',
  PRIMARY KEY (`difference_id`),
  KEY `idx_difference_status` (`confirm_status`),
  KEY `fk_difference_stocktake_line` (`stocktake_line_id`),
  CONSTRAINT `fk_difference_stocktake_line` FOREIGN KEY (`stocktake_line_id`) REFERENCES `inv_stocktake_line` (`stocktake_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='盘点差异表';

CREATE TABLE `inv_transaction` (
  `transaction_id` bigint NOT NULL AUTO_INCREMENT COMMENT '库存流水ID',
  `transaction_no` varchar(80) NOT NULL COMMENT '库存流水号',
  `inventory_id` bigint DEFAULT NULL COMMENT '库存ID',
  `warehouse_id` bigint NOT NULL COMMENT '仓库ID',
  `location_id` bigint NOT NULL COMMENT '库位ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `business_type` varchar(40) NOT NULL COMMENT '业务类型：INBOUND/OUTBOUND/MOVE/ADJUST/FREEZE/UNFREEZE',
  `source_doc_type` varchar(40) NOT NULL COMMENT '来源单据类型',
  `source_doc_id` bigint NOT NULL COMMENT '来源单据ID',
  `before_qty` decimal(18,3) NOT NULL COMMENT '变更前数量',
  `change_qty` decimal(18,3) NOT NULL COMMENT '变更数量',
  `after_qty` decimal(18,3) NOT NULL COMMENT '变更后数量',
  `operated_by` bigint DEFAULT NULL COMMENT '操作人',
  `operated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
  PRIMARY KEY (`transaction_id`),
  UNIQUE KEY `uk_inventory_txn_no` (`transaction_no`),
  KEY `idx_txn_item_batch_time` (`item_id`,`batch_id`,`operated_at`),
  KEY `idx_txn_source` (`source_doc_type`,`source_doc_id`),
  KEY `fk_txn_inventory` (`inventory_id`),
  KEY `fk_txn_warehouse` (`warehouse_id`),
  KEY `fk_txn_location` (`location_id`),
  KEY `fk_txn_batch` (`batch_id`),
  KEY `fk_txn_user` (`operated_by`),
  CONSTRAINT `fk_txn_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_txn_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_txn_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_txn_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_txn_user` FOREIGN KEY (`operated_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_txn_warehouse` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存变更流水表，用于全流程追溯';

CREATE TABLE `iot_event` (
  `event_id` bigint NOT NULL AUTO_INCREMENT COMMENT 'IoT事件ID',
  `device_code` varchar(80) NOT NULL COMMENT '设备编码',
  `event_type` varchar(50) NOT NULL COMMENT '事件类型',
  `location_id` bigint DEFAULT NULL COMMENT '关联库位',
  `payload_json` json DEFAULT NULL COMMENT '原始事件JSON',
  `event_time` datetime NOT NULL COMMENT '事件时间',
  `processed_flag` tinyint NOT NULL DEFAULT '0' COMMENT '是否处理',
  PRIMARY KEY (`event_id`),
  KEY `idx_iot_device_time` (`device_code`,`event_time`),
  KEY `idx_iot_processed` (`processed_flag`,`event_time`),
  KEY `fk_iot_location` (`location_id`),
  CONSTRAINT `fk_iot_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='IoT设备事件表';

CREATE TABLE `md_bom_header` (
  `bom_id` bigint NOT NULL AUTO_INCREMENT,
  `product_item_id` bigint NOT NULL,
  `bom_version` varchar(32) NOT NULL DEFAULT 'V1',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED',
  `remark` varchar(255) DEFAULT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`bom_id`),
  UNIQUE KEY `uk_bom_product_ver` (`product_item_id`,`bom_version`),
  KEY `idx_bom_product_status` (`product_item_id`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `md_bom_line` (
  `bom_line_id` bigint NOT NULL AUTO_INCREMENT,
  `bom_id` bigint NOT NULL,
  `component_item_id` bigint NOT NULL,
  `qty_per` decimal(18,3) NOT NULL DEFAULT '1.000',
  `line_no` int NOT NULL DEFAULT '1',
  `remark` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`bom_line_id`),
  KEY `idx_bom_line_header` (`bom_id`),
  KEY `idx_bom_line_component` (`component_item_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `md_customer` (
  `customer_id` bigint NOT NULL AUTO_INCREMENT COMMENT '客户ID',
  `customer_code` varchar(50) NOT NULL COMMENT '客户编码',
  `customer_name` varchar(150) NOT NULL COMMENT '客户名称',
  `contact_name` varchar(80) DEFAULT NULL COMMENT '联系人',
  `contact_phone` varchar(30) DEFAULT NULL COMMENT '联系电话',
  `erp_customer_code` varchar(80) DEFAULT NULL COMMENT 'ERP客户编码',
  `status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '状态',
  PRIMARY KEY (`customer_id`),
  UNIQUE KEY `uk_md_customer_code` (`customer_code`),
  KEY `idx_md_customer_erp` (`erp_customer_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户主数据表';

CREATE TABLE `ord_customer_order` (
  `order_id` bigint NOT NULL AUTO_INCREMENT COMMENT '客户订单ID',
  `order_no` varchar(80) NOT NULL COMMENT '客户订单号',
  `customer_id` bigint NOT NULL COMMENT '客户ID',
  `source_system_id` bigint DEFAULT NULL COMMENT '来源系统',
  `erp_order_no` varchar(80) DEFAULT NULL COMMENT 'ERP订单号',
  `order_date` date NOT NULL COMMENT '下单日期',
  `delivery_date` date DEFAULT NULL COMMENT '交付日期',
  `order_status` varchar(30) NOT NULL DEFAULT 'PENDING_REVIEW' COMMENT '订单状态',
  `approved_by` bigint DEFAULT NULL COMMENT '审核人',
  `approved_at` datetime DEFAULT NULL COMMENT '审核时间',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`order_id`),
  UNIQUE KEY `uk_ord_customer_order_no` (`order_no`),
  KEY `idx_ord_customer_status` (`customer_id`,`order_status`),
  KEY `idx_ord_erp_order` (`erp_order_no`),
  KEY `fk_order_source_system` (`source_system_id`),
  KEY `fk_order_approved_by` (`approved_by`),
  CONSTRAINT `fk_order_approved_by` FOREIGN KEY (`approved_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_order_customer` FOREIGN KEY (`customer_id`) REFERENCES `md_customer` (`customer_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_order_source_system` FOREIGN KEY (`source_system_id`) REFERENCES `int_system` (`system_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户订单表';

CREATE TABLE `ord_customer_order_line` (
  `order_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '客户订单明细ID',
  `order_id` bigint NOT NULL COMMENT '客户订单ID',
  `item_id` bigint NOT NULL COMMENT '需求物料/产品',
  `ordered_qty` decimal(18,3) NOT NULL COMMENT '订单数量',
  `issued_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '已领/已出库数量',
  `required_date` date DEFAULT NULL COMMENT '需求日期',
  `line_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '明细状态',
  PRIMARY KEY (`order_line_id`),
  KEY `idx_order_line_order` (`order_id`),
  KEY `idx_order_line_item` (`item_id`),
  CONSTRAINT `fk_order_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_order_line_order` FOREIGN KEY (`order_id`) REFERENCES `ord_customer_order` (`order_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户订单明细表';

CREATE TABLE `out_generate_exception` (
  `exception_id` bigint NOT NULL AUTO_INCREMENT,
  `agent_task_id` bigint DEFAULT NULL,
  `requisition_id` bigint NOT NULL,
  `requisition_no` varchar(64) DEFAULT NULL,
  `plan_id` bigint DEFAULT NULL,
  `plan_no` varchar(64) DEFAULT NULL,
  `item_id` bigint DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `shortage_qty` decimal(18,3) DEFAULT NULL,
  `exception_type` varchar(32) NOT NULL DEFAULT 'SHORTAGE',
  `exception_desc` varchar(512) DEFAULT NULL,
  `exception_status` varchar(32) NOT NULL DEFAULT 'OPEN',
  `resolve_result` varchar(256) DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `resolved_at` datetime DEFAULT NULL,
  PRIMARY KEY (`exception_id`),
  KEY `idx_out_gen_ex_req` (`requisition_id`),
  KEY `idx_out_gen_ex_status` (`exception_status`),
  KEY `idx_out_gen_ex_task` (`agent_task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `pmc_production_plan` (
  `plan_id` bigint NOT NULL AUTO_INCREMENT COMMENT '生产计划ID',
  `plan_no` varchar(80) NOT NULL COMMENT '生产计划号',
  `source_system_id` bigint DEFAULT NULL COMMENT '来源系统',
  `source_order_id` bigint DEFAULT NULL COMMENT '来源客户订单ID',
  `mes_plan_no` varchar(80) DEFAULT NULL COMMENT 'MES计划号',
  `plan_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '计划状态',
  `planned_start_date` date DEFAULT NULL COMMENT '计划开始日期',
  `planned_end_date` date DEFAULT NULL COMMENT '计划结束日期',
  `created_by` bigint DEFAULT NULL COMMENT '创建人',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `kitting_rate` int DEFAULT NULL COMMENT '最近一次齐套率%',
  `kitting_checked_at` datetime DEFAULT NULL COMMENT '最近齐套校验时间',
  `shortage_analysis_json` text COMMENT '缺料分型快照 JSON',
  `kitting_lines_json` text COMMENT '全量齐套行快照 JSON',
  PRIMARY KEY (`plan_id`),
  UNIQUE KEY `uk_pmc_plan_no` (`plan_no`),
  KEY `idx_pmc_plan_mes` (`mes_plan_no`),
  KEY `fk_plan_source_system` (`source_system_id`),
  KEY `fk_plan_created_by` (`created_by`),
  KEY `idx_pmc_plan_source_order` (`source_order_id`),
  CONSTRAINT `fk_plan_created_by` FOREIGN KEY (`created_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_plan_source_system` FOREIGN KEY (`source_system_id`) REFERENCES `int_system` (`system_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='生产计划表，承接MES计划或PMC手工计划';

CREATE TABLE `pmc_requisition_order` (
  `requisition_id` bigint NOT NULL AUTO_INCREMENT COMMENT '生产领料单ID',
  `requisition_no` varchar(80) NOT NULL COMMENT '生产领料单号',
  `source_order_id` bigint DEFAULT NULL COMMENT '来源客户订单',
  `source_plan_id` bigint DEFAULT NULL COMMENT '来源生产计划',
  `requisition_dept` varchar(100) DEFAULT NULL COMMENT '领料部门',
  `requested_by` bigint DEFAULT NULL COMMENT '领料申请人',
  `requested_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '申请时间',
  `requisition_status` varchar(30) NOT NULL DEFAULT 'PENDING_OUTBOUND' COMMENT '领料单状态',
  PRIMARY KEY (`requisition_id`),
  UNIQUE KEY `uk_pmc_requisition_no` (`requisition_no`),
  KEY `idx_req_order` (`source_order_id`),
  KEY `idx_req_plan` (`source_plan_id`),
  KEY `fk_req_requested_by` (`requested_by`),
  CONSTRAINT `fk_req_order` FOREIGN KEY (`source_order_id`) REFERENCES `ord_customer_order` (`order_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_req_plan` FOREIGN KEY (`source_plan_id`) REFERENCES `pmc_production_plan` (`plan_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_req_requested_by` FOREIGN KEY (`requested_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='生产领料单表';

CREATE TABLE `out_order` (
  `outbound_id` bigint NOT NULL AUTO_INCREMENT COMMENT '出库单ID',
  `outbound_no` varchar(80) NOT NULL COMMENT '出库单号',
  `requisition_id` bigint DEFAULT NULL COMMENT '来源生产领料单',
  `outbound_type` varchar(30) NOT NULL DEFAULT 'PRODUCTION_ISSUE' COMMENT '出库类型',
  `warehouse_id` bigint NOT NULL COMMENT '出库仓库',
  `outbound_status` varchar(30) NOT NULL DEFAULT 'PENDING_PICK' COMMENT '出库状态',
  `approved_by` bigint DEFAULT NULL COMMENT '审核人',
  `approved_at` datetime DEFAULT NULL COMMENT '审核时间',
  PRIMARY KEY (`outbound_id`),
  UNIQUE KEY `uk_outbound_no` (`outbound_no`),
  KEY `idx_outbound_req` (`requisition_id`),
  KEY `idx_outbound_status` (`warehouse_id`,`outbound_status`),
  KEY `fk_outbound_approved_by` (`approved_by`),
  CONSTRAINT `fk_outbound_approved_by` FOREIGN KEY (`approved_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_outbound_req` FOREIGN KEY (`requisition_id`) REFERENCES `pmc_requisition_order` (`requisition_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_outbound_wh` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='出库单表';

CREATE TABLE `pmc_requisition_line` (
  `requisition_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '生产领料单明细ID',
  `requisition_id` bigint NOT NULL COMMENT '领料单ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `required_qty` decimal(18,3) NOT NULL COMMENT '需求数量',
  `issued_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '已出库数量',
  `required_at` datetime DEFAULT NULL COMMENT '需求时间',
  `line_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '明细状态',
  PRIMARY KEY (`requisition_line_id`),
  KEY `idx_req_line_req` (`requisition_id`),
  KEY `idx_req_line_item` (`item_id`),
  CONSTRAINT `fk_req_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_req_line_req` FOREIGN KEY (`requisition_id`) REFERENCES `pmc_requisition_order` (`requisition_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='生产领料明细表';

CREATE TABLE `out_order_line` (
  `outbound_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '出库明细ID',
  `outbound_id` bigint NOT NULL COMMENT '出库单ID',
  `requisition_line_id` bigint DEFAULT NULL COMMENT '来源领料明细',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `plan_qty` decimal(18,3) NOT NULL COMMENT '计划出库数量',
  `picked_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '已拣数量',
  `shipped_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '已出库数量',
  `line_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '明细状态',
  PRIMARY KEY (`outbound_line_id`),
  KEY `idx_out_line_outbound` (`outbound_id`),
  KEY `idx_out_line_item` (`item_id`),
  KEY `fk_out_line_req_line` (`requisition_line_id`),
  CONSTRAINT `fk_out_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_out_line_outbound` FOREIGN KEY (`outbound_id`) REFERENCES `out_order` (`outbound_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_out_line_req_line` FOREIGN KEY (`requisition_line_id`) REFERENCES `pmc_requisition_line` (`requisition_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='出库明细表';

CREATE TABLE `out_picking_task` (
  `picking_task_id` bigint NOT NULL AUTO_INCREMENT COMMENT '拣货任务ID',
  `picking_task_no` varchar(80) NOT NULL COMMENT '拣货任务号',
  `outbound_id` bigint NOT NULL COMMENT '出库单ID',
  `assigned_to` bigint DEFAULT NULL COMMENT '分配给仓管员',
  `task_status` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '任务状态',
  `planned_pick_time` datetime DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `priority` varchar(10) DEFAULT NULL,
  `product_name` varchar(150) DEFAULT NULL,
  `plan_qty` decimal(18,3) DEFAULT NULL,
  `unit` varchar(16) DEFAULT NULL,
  `handler_name` varchar(64) DEFAULT NULL,
  `cancelled` tinyint NOT NULL DEFAULT '0',
  `work_order_no` varchar(64) DEFAULT NULL,
  `requisition_no` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`picking_task_id`),
  UNIQUE KEY `uk_picking_task_no` (`picking_task_no`),
  KEY `idx_picking_outbound` (`outbound_id`),
  KEY `fk_picking_assigned_to` (`assigned_to`),
  CONSTRAINT `fk_picking_assigned_to` FOREIGN KEY (`assigned_to`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_picking_outbound` FOREIGN KEY (`outbound_id`) REFERENCES `out_order` (`outbound_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='拣货任务表';

CREATE TABLE `out_picking_line` (
  `picking_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '拣货明细ID',
  `picking_task_id` bigint NOT NULL COMMENT '拣货任务ID',
  `outbound_line_id` bigint NOT NULL COMMENT '出库明细ID',
  `inventory_id` bigint NOT NULL COMMENT '库存ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `location_id` bigint NOT NULL COMMENT '库位ID',
  `plan_pick_qty` decimal(18,3) NOT NULL COMMENT '计划拣货数量',
  `actual_pick_qty` decimal(18,3) NOT NULL DEFAULT '0.000' COMMENT '实际拣货数量',
  `worker_scanned_qty` decimal(18,3) NOT NULL DEFAULT '0.000',
  PRIMARY KEY (`picking_line_id`),
  KEY `idx_picking_line_task` (`picking_task_id`),
  KEY `idx_picking_line_inventory` (`inventory_id`),
  KEY `fk_pick_line_out_line` (`outbound_line_id`),
  KEY `fk_pick_line_item` (`item_id`),
  KEY `fk_pick_line_batch` (`batch_id`),
  KEY `fk_pick_line_location` (`location_id`),
  CONSTRAINT `fk_pick_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_pick_line_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_pick_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_pick_line_location` FOREIGN KEY (`location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_pick_line_out_line` FOREIGN KEY (`outbound_line_id`) REFERENCES `out_order_line` (`outbound_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_pick_line_task` FOREIGN KEY (`picking_task_id`) REFERENCES `out_picking_task` (`picking_task_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='拣货明细表';

CREATE TABLE `out_review_task` (
  `review_task_id` bigint NOT NULL AUTO_INCREMENT COMMENT '复核任务ID',
  `review_task_no` varchar(80) NOT NULL COMMENT '复核任务号',
  `outbound_id` bigint NOT NULL COMMENT '出库单ID',
  `reviewed_by` bigint DEFAULT NULL COMMENT '复核人',
  `reviewed_at` datetime DEFAULT NULL COMMENT '复核时间',
  `review_result` varchar(30) NOT NULL DEFAULT 'PENDING' COMMENT '复核结果',
  PRIMARY KEY (`review_task_id`),
  UNIQUE KEY `uk_review_task_no` (`review_task_no`),
  KEY `idx_review_outbound` (`outbound_id`),
  KEY `fk_review_user` (`reviewed_by`),
  CONSTRAINT `fk_review_outbound` FOREIGN KEY (`outbound_id`) REFERENCES `out_order` (`outbound_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_review_user` FOREIGN KEY (`reviewed_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='出库复核任务表';

CREATE TABLE `out_review_line` (
  `review_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '复核明细ID',
  `review_task_id` bigint NOT NULL COMMENT '复核任务ID',
  `picking_line_id` bigint NOT NULL COMMENT '拣货明细ID',
  `review_qty` decimal(18,3) NOT NULL COMMENT '复核数量',
  `review_result` varchar(30) NOT NULL COMMENT '复核结果',
  PRIMARY KEY (`review_line_id`),
  KEY `idx_review_line_task` (`review_task_id`),
  KEY `fk_review_line_pick` (`picking_line_id`),
  CONSTRAINT `fk_review_line_pick` FOREIGN KEY (`picking_line_id`) REFERENCES `out_picking_line` (`picking_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_review_line_task` FOREIGN KEY (`review_task_id`) REFERENCES `out_review_task` (`review_task_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='出库复核明细表';

CREATE TABLE `out_review_exception` (
  `exception_id` bigint NOT NULL AUTO_INCREMENT COMMENT '复核异常ID',
  `review_line_id` bigint NOT NULL COMMENT '复核明细ID',
  `exception_type` varchar(50) NOT NULL COMMENT '异常类型',
  `exception_desc` varchar(500) NOT NULL COMMENT '异常说明',
  `exception_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '异常状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`exception_id`),
  KEY `idx_review_exception_status` (`exception_status`),
  KEY `fk_review_exception_line` (`review_line_id`),
  CONSTRAINT `fk_review_exception_line` FOREIGN KEY (`review_line_id`) REFERENCES `out_review_line` (`review_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='出库复核异常表';

CREATE TABLE `pmc_production_plan_line` (
  `plan_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '生产计划明细ID',
  `plan_id` bigint NOT NULL COMMENT '生产计划ID',
  `item_id` bigint NOT NULL COMMENT '需求物料/产品',
  `required_qty` decimal(18,3) NOT NULL COMMENT '需求数量',
  `due_date` date DEFAULT NULL COMMENT '需求日期',
  `line_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '明细状态',
  PRIMARY KEY (`plan_line_id`),
  KEY `idx_plan_line_plan` (`plan_id`),
  KEY `idx_plan_line_item_due` (`item_id`,`due_date`),
  CONSTRAINT `fk_plan_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_plan_line_plan` FOREIGN KEY (`plan_id`) REFERENCES `pmc_production_plan` (`plan_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='生产计划明细表';

CREATE TABLE `qua_inspect_item` (
  `inspect_item_id` bigint NOT NULL AUTO_INCREMENT,
  `item_code` varchar(64) NOT NULL,
  `item_name` varchar(128) NOT NULL,
  `item_type` varchar(32) NOT NULL COMMENT 'APPEARANCE/DIMENSION/PERFORMANCE/OTHER',
  `unit` varchar(32) DEFAULT NULL,
  `default_standard` varchar(512) DEFAULT NULL,
  `critical_flag` tinyint NOT NULL DEFAULT '0',
  `status` varchar(16) NOT NULL DEFAULT 'ENABLED',
  `sort_no` int NOT NULL DEFAULT '0',
  `remark` varchar(255) DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`inspect_item_id`),
  UNIQUE KEY `item_code` (`item_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `qua_inspect_standard` (
  `standard_id` bigint NOT NULL AUTO_INCREMENT,
  `standard_code` varchar(64) NOT NULL,
  `standard_name` varchar(128) NOT NULL,
  `md_item_id` bigint DEFAULT NULL COMMENT '关联 md_item，空表示通用标准',
  `version_no` varchar(32) NOT NULL DEFAULT 'A',
  `aql_level` varchar(16) NOT NULL DEFAULT 'II',
  `aql_value` decimal(10,2) NOT NULL DEFAULT '1.50',
  `drawing_no` varchar(64) DEFAULT NULL,
  `status` varchar(16) NOT NULL DEFAULT 'ENABLED',
  `remark` varchar(255) DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`standard_id`),
  UNIQUE KEY `standard_code` (`standard_code`),
  KEY `idx_std_item` (`md_item_id`),
  KEY `idx_std_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `qua_inspect_standard_line` (
  `line_id` bigint NOT NULL AUTO_INCREMENT,
  `standard_id` bigint NOT NULL,
  `inspect_item_id` bigint NOT NULL,
  `required_flag` tinyint NOT NULL DEFAULT '1',
  `standard_text` varchar(512) DEFAULT NULL,
  `nominal` decimal(18,4) DEFAULT NULL,
  `lower_tol` decimal(18,4) DEFAULT NULL,
  `upper_tol` decimal(18,4) DEFAULT NULL,
  `min_value` decimal(18,4) DEFAULT NULL,
  `max_value` decimal(18,4) DEFAULT NULL,
  `unit` varchar(32) DEFAULT NULL,
  `critical_flag` tinyint NOT NULL DEFAULT '0',
  `sort_no` int NOT NULL DEFAULT '0',
  PRIMARY KEY (`line_id`),
  UNIQUE KEY `uk_std_item` (`standard_id`,`inspect_item_id`),
  KEY `idx_line_std` (`standard_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `qua_quality_issue` (
  `issue_id` bigint NOT NULL AUTO_INCREMENT COMMENT '质量问题ID',
  `issue_no` varchar(80) NOT NULL COMMENT '质量问题编号',
  `inspection_line_id` bigint NOT NULL COMMENT '质检明细ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `issue_type` varchar(50) NOT NULL COMMENT '问题类型',
  `issue_desc` varchar(500) NOT NULL COMMENT '问题描述',
  `unqualified_qty` decimal(18,3) NOT NULL COMMENT '不合格数量',
  `handling_suggestion` varchar(255) DEFAULT NULL COMMENT '处理建议',
  `issue_status` varchar(30) NOT NULL DEFAULT 'OPEN' COMMENT '问题状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`issue_id`),
  UNIQUE KEY `uk_quality_issue_no` (`issue_no`),
  KEY `idx_issue_batch_status` (`batch_id`,`issue_status`),
  KEY `fk_issue_inspection_line` (`inspection_line_id`),
  KEY `fk_issue_item` (`item_id`),
  CONSTRAINT `fk_issue_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_issue_inspection_line` FOREIGN KEY (`inspection_line_id`) REFERENCES `qua_inspection_line` (`inspection_line_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_issue_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='质量问题记录表';

CREATE TABLE `qua_return_order` (
  `return_id` bigint NOT NULL AUTO_INCREMENT COMMENT '退货单ID',
  `return_no` varchar(80) NOT NULL COMMENT '退货单号',
  `supplier_id` bigint NOT NULL COMMENT '供应商ID',
  `issue_id` bigint DEFAULT NULL COMMENT '关联质量问题',
  `return_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '退货状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`return_id`),
  UNIQUE KEY `uk_return_no` (`return_no`),
  KEY `idx_return_supplier` (`supplier_id`),
  KEY `fk_return_issue` (`issue_id`),
  CONSTRAINT `fk_return_issue` FOREIGN KEY (`issue_id`) REFERENCES `qua_quality_issue` (`issue_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_return_supplier` FOREIGN KEY (`supplier_id`) REFERENCES `md_supplier` (`supplier_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='质量退货单表';

CREATE TABLE `qua_return_line` (
  `return_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '退货明细ID',
  `return_id` bigint NOT NULL COMMENT '退货单ID',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `return_qty` decimal(18,3) NOT NULL COMMENT '退货数量',
  PRIMARY KEY (`return_line_id`),
  KEY `idx_return_line_return` (`return_id`),
  KEY `fk_return_line_item` (`item_id`),
  KEY `fk_return_line_batch` (`batch_id`),
  CONSTRAINT `fk_return_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_return_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_return_line_return` FOREIGN KEY (`return_id`) REFERENCES `qua_return_order` (`return_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='质量退货明细表';

CREATE TABLE `rfid_tag` (
  `rfid_id` bigint NOT NULL AUTO_INCREMENT COMMENT 'RFID标签ID',
  `epc_code` varchar(150) NOT NULL COMMENT 'EPC编码',
  `bind_type` varchar(30) NOT NULL COMMENT '绑定对象：ITEM/BATCH/LOCATION/CONTAINER',
  `bind_id` bigint NOT NULL COMMENT '绑定对象ID',
  `tag_status` varchar(30) NOT NULL DEFAULT 'ACTIVE' COMMENT '标签状态',
  `last_seen_at` datetime DEFAULT NULL COMMENT '最后读取时间',
  PRIMARY KEY (`rfid_id`),
  UNIQUE KEY `uk_rfid_epc` (`epc_code`),
  KEY `idx_rfid_bind` (`bind_type`,`bind_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='RFID标签表';

CREATE TABLE `sys_audit_log` (
  `audit_id` bigint NOT NULL AUTO_INCREMENT COMMENT '审计日志ID',
  `user_id` bigint DEFAULT NULL COMMENT '用户ID',
  `operation_type` varchar(50) NOT NULL COMMENT '操作类型',
  `object_type` varchar(80) NOT NULL COMMENT '对象类型',
  `object_id` bigint DEFAULT NULL COMMENT '对象ID',
  `before_json` json DEFAULT NULL COMMENT '变更前JSON',
  `after_json` json DEFAULT NULL COMMENT '变更后JSON',
  `ip_address` varchar(45) DEFAULT NULL COMMENT 'IP地址',
  `user_agent` varchar(512) DEFAULT NULL,
  `operation_result` varchar(32) DEFAULT NULL,
  `operated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作时间',
  PRIMARY KEY (`audit_id`),
  KEY `idx_audit_object` (`object_type`,`object_id`),
  KEY `idx_audit_user_time` (`user_id`,`operated_at`),
  CONSTRAINT `fk_audit_user` FOREIGN KEY (`user_id`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统审计日志表';

CREATE TABLE `sys_permission` (
  `permission_id` bigint NOT NULL AUTO_INCREMENT COMMENT '权限ID',
  `permission_code` varchar(100) NOT NULL COMMENT '权限编码',
  `permission_name` varchar(100) NOT NULL COMMENT '权限名称',
  `resource_type` varchar(30) NOT NULL COMMENT '资源类型：MENU/BUTTON/API/DATA',
  `resource_path` varchar(255) DEFAULT NULL COMMENT '资源路径',
  `permission_group` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`permission_id`),
  UNIQUE KEY `uk_sys_permission_code` (`permission_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='权限资源表';

CREATE TABLE `sys_role` (
  `role_id` bigint NOT NULL AUTO_INCREMENT COMMENT '角色ID',
  `role_code` varchar(50) NOT NULL COMMENT '角色编码',
  `role_name` varchar(100) NOT NULL COMMENT '角色名称',
  `role_status` varchar(20) NOT NULL DEFAULT 'ENABLED' COMMENT '角色状态',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`role_id`),
  UNIQUE KEY `uk_sys_role_code` (`role_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色表';

CREATE TABLE `sys_role_permission` (
  `role_id` bigint NOT NULL COMMENT '角色ID',
  `permission_id` bigint NOT NULL COMMENT '权限ID',
  PRIMARY KEY (`role_id`,`permission_id`),
  KEY `fk_role_perm_perm` (`permission_id`),
  CONSTRAINT `fk_role_perm_perm` FOREIGN KEY (`permission_id`) REFERENCES `sys_permission` (`permission_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_role_perm_role` FOREIGN KEY (`role_id`) REFERENCES `sys_role` (`role_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色权限关联表';

CREATE TABLE `sys_user_role` (
  `user_id` bigint NOT NULL COMMENT '用户ID',
  `role_id` bigint NOT NULL COMMENT '角色ID',
  PRIMARY KEY (`user_id`,`role_id`),
  KEY `fk_user_role_role` (`role_id`),
  CONSTRAINT `fk_user_role_role` FOREIGN KEY (`role_id`) REFERENCES `sys_role` (`role_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_user_role_user` FOREIGN KEY (`user_id`) REFERENCES `sys_user` (`user_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='用户角色关联表';

CREATE TABLE `wh_exception` (
  `exception_id` bigint NOT NULL AUTO_INCREMENT,
  `exception_no` varchar(64) NOT NULL,
  `related_doc_no` varchar(64) DEFAULT NULL,
  `requisition_id` bigint DEFAULT NULL,
  `outbound_id` bigint DEFAULT NULL,
  `picking_task_id` bigint DEFAULT NULL,
  `stage` varchar(32) NOT NULL,
  `exception_type` varchar(64) NOT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `description` varchar(512) DEFAULT NULL,
  `suggestion` varchar(512) DEFAULT NULL,
  `handle_result` varchar(512) DEFAULT NULL,
  `exception_status` varchar(32) NOT NULL DEFAULT 'PENDING',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `resolved_at` datetime DEFAULT NULL,
  PRIMARY KEY (`exception_id`),
  UNIQUE KEY `uk_wh_exception_no` (`exception_no`),
  KEY `idx_wh_ex_status` (`exception_status`),
  KEY `idx_wh_ex_outbound` (`outbound_id`),
  KEY `idx_wh_ex_picking` (`picking_task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `wh_transfer_order` (
  `transfer_id` bigint NOT NULL AUTO_INCREMENT COMMENT '移库单ID',
  `transfer_no` varchar(80) NOT NULL COMMENT '移库单号',
  `warehouse_id` bigint NOT NULL COMMENT '仓库ID',
  `transfer_reason` varchar(255) DEFAULT NULL COMMENT '移库原因',
  `transfer_status` varchar(30) NOT NULL DEFAULT 'DRAFT' COMMENT '移库状态',
  `operated_by` bigint DEFAULT NULL COMMENT '操作人',
  `operated_at` datetime DEFAULT NULL COMMENT '操作时间',
  PRIMARY KEY (`transfer_id`),
  UNIQUE KEY `uk_transfer_no` (`transfer_no`),
  KEY `idx_transfer_status` (`warehouse_id`,`transfer_status`),
  KEY `fk_transfer_user` (`operated_by`),
  CONSTRAINT `fk_transfer_user` FOREIGN KEY (`operated_by`) REFERENCES `sys_user` (`user_id`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_wh` FOREIGN KEY (`warehouse_id`) REFERENCES `wh_warehouse` (`warehouse_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='移库单表';

CREATE TABLE `wh_transfer_line` (
  `transfer_line_id` bigint NOT NULL AUTO_INCREMENT COMMENT '移库明细ID',
  `transfer_id` bigint NOT NULL COMMENT '移库单ID',
  `inventory_id` bigint NOT NULL COMMENT '源库存ID',
  `from_location_id` bigint NOT NULL COMMENT '源库位',
  `to_location_id` bigint NOT NULL COMMENT '目标库位',
  `item_id` bigint NOT NULL COMMENT '物料ID',
  `batch_id` bigint NOT NULL COMMENT '批次ID',
  `transfer_qty` decimal(18,3) NOT NULL COMMENT '移库数量',
  PRIMARY KEY (`transfer_line_id`),
  KEY `idx_transfer_line_order` (`transfer_id`),
  KEY `idx_transfer_line_locations` (`from_location_id`,`to_location_id`),
  KEY `fk_transfer_line_inventory` (`inventory_id`),
  KEY `fk_transfer_line_to` (`to_location_id`),
  KEY `fk_transfer_line_item` (`item_id`),
  KEY `fk_transfer_line_batch` (`batch_id`),
  CONSTRAINT `fk_transfer_line_batch` FOREIGN KEY (`batch_id`) REFERENCES `md_batch` (`batch_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_line_from` FOREIGN KEY (`from_location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_line_inventory` FOREIGN KEY (`inventory_id`) REFERENCES `inv_inventory` (`inventory_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_line_item` FOREIGN KEY (`item_id`) REFERENCES `md_item` (`item_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_line_order` FOREIGN KEY (`transfer_id`) REFERENCES `wh_transfer_order` (`transfer_id`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_transfer_line_to` FOREIGN KEY (`to_location_id`) REFERENCES `wh_location` (`location_id`) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='移库明细表';

CREATE TABLE `worker_exception` (
  `exception_id` bigint NOT NULL AUTO_INCREMENT,
  `picking_task_id` bigint NOT NULL,
  `picking_line_id` bigint DEFAULT NULL,
  `worker_id` bigint NOT NULL,
  `work_order_no` varchar(64) DEFAULT NULL,
  `requisition_no` varchar(64) DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `required_qty` decimal(18,3) DEFAULT NULL,
  `actual_qty` decimal(18,3) DEFAULT NULL,
  `shortage_qty` decimal(18,3) DEFAULT NULL,
  `exception_type` varchar(32) NOT NULL,
  `exception_note` varchar(512) DEFAULT NULL,
  `location_code` varchar(64) DEFAULT NULL,
  `exception_status` varchar(32) NOT NULL DEFAULT 'PENDING_WAREHOUSE',
  `submitted_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`exception_id`),
  KEY `idx_worker_ex_task` (`picking_task_id`),
  KEY `idx_worker_ex_worker` (`worker_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_handover` (
  `handover_id` bigint NOT NULL AUTO_INCREMENT,
  `picking_task_id` bigint NOT NULL,
  `worker_id` bigint NOT NULL,
  `work_order_no` varchar(64) DEFAULT NULL,
  `requisition_no` varchar(64) DEFAULT NULL,
  `warehouse_handler` varchar(64) DEFAULT NULL,
  `handover_time` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `remark` varchar(256) DEFAULT NULL,
  PRIMARY KEY (`handover_id`),
  UNIQUE KEY `uk_handover_task` (`picking_task_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_notification` (
  `notification_id` bigint NOT NULL AUTO_INCREMENT,
  `worker_id` bigint NOT NULL,
  `notify_type` varchar(32) NOT NULL,
  `title` varchar(128) NOT NULL,
  `content` varchar(512) DEFAULT NULL,
  `related_doc` varchar(64) DEFAULT NULL,
  `picking_task_id` bigint DEFAULT NULL,
  `read_flag` tinyint NOT NULL DEFAULT '0',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`notification_id`),
  KEY `idx_worker_notify_worker` (`worker_id`),
  KEY `idx_worker_notify_read` (`worker_id`,`read_flag`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_process_transfer` (
  `transfer_id` bigint NOT NULL AUTO_INCREMENT,
  `worker_id` bigint NOT NULL,
  `transfer_card` varchar(64) DEFAULT NULL,
  `container_code` varchar(64) DEFAULT NULL,
  `from_process` varchar(64) NOT NULL,
  `to_process` varchar(64) NOT NULL,
  `work_order_no` varchar(64) DEFAULT NULL,
  `item_id` bigint DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `qty` decimal(18,3) NOT NULL DEFAULT '1.000',
  `transfer_status` varchar(32) NOT NULL DEFAULT 'TRANSFERRED',
  `remark` varchar(256) DEFAULT NULL,
  `submitted_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`transfer_id`),
  KEY `idx_worker_transfer_worker` (`worker_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_production_completion` (
  `completion_id` bigint NOT NULL AUTO_INCREMENT,
  `worker_id` bigint NOT NULL,
  `work_order_no` varchar(64) NOT NULL,
  `item_id` bigint DEFAULT NULL,
  `batch_id` bigint DEFAULT NULL,
  `inventory_id` bigint DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `material_code` varchar(64) DEFAULT NULL,
  `batch_no` varchar(64) DEFAULT NULL,
  `qty` decimal(18,3) NOT NULL,
  `barcode_value` varchar(128) DEFAULT NULL,
  `warehouse_id` bigint DEFAULT NULL,
  `location_id` bigint DEFAULT NULL,
  `location_code` varchar(64) DEFAULT NULL,
  `completion_status` varchar(32) NOT NULL DEFAULT 'COMPLETED',
  `remark` varchar(256) DEFAULT NULL,
  `submitted_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`completion_id`),
  KEY `idx_worker_completion_worker` (`worker_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_replenish_request` (
  `replenish_id` bigint NOT NULL AUTO_INCREMENT,
  `picking_task_id` bigint DEFAULT NULL,
  `picking_line_id` bigint DEFAULT NULL,
  `worker_id` bigint NOT NULL,
  `work_order_no` varchar(64) DEFAULT NULL,
  `requisition_no` varchar(64) DEFAULT NULL,
  `product_name` varchar(128) DEFAULT NULL,
  `item_id` bigint DEFAULT NULL,
  `material_code` varchar(64) DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `spec_model` varchar(128) DEFAULT NULL,
  `request_qty` decimal(18,3) NOT NULL,
  `reason` varchar(64) NOT NULL,
  `note` varchar(512) DEFAULT NULL,
  `request_status` varchar(32) NOT NULL DEFAULT 'PENDING_REVIEW',
  `submitted_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `handler_name` varchar(64) DEFAULT NULL,
  PRIMARY KEY (`replenish_id`),
  KEY `idx_wr_worker` (`worker_id`),
  KEY `idx_wr_task` (`picking_task_id`),
  KEY `idx_wr_status` (`request_status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `worker_scan_record` (
  `scan_id` bigint NOT NULL AUTO_INCREMENT,
  `picking_task_id` bigint NOT NULL,
  `picking_line_id` bigint DEFAULT NULL,
  `worker_id` bigint NOT NULL,
  `barcode_value` varchar(128) NOT NULL,
  `item_id` bigint DEFAULT NULL,
  `batch_id` bigint DEFAULT NULL,
  `material_name` varchar(128) DEFAULT NULL,
  `batch_no` varchar(64) DEFAULT NULL,
  `scan_result` varchar(32) NOT NULL,
  `result_message` varchar(256) DEFAULT NULL,
  `scanned_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`scan_id`),
  KEY `idx_worker_scan_task` (`picking_task_id`),
  KEY `idx_worker_scan_worker` (`worker_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `face_consent` (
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

CREATE TABLE `face_re_enroll` (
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
