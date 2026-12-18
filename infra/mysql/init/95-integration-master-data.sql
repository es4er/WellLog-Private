-- Prerequisite master data for the local ERP/MES order-sync example.
-- Matches pmc_demo_data.sql and logging_materials_seed.sql, without importing
-- historical orders or creating/changing stock, batches, reservations or plans.
-- IDs 1/2 are the external-system IDs used by the existing simulator.
-- Existing records are retained; conflicting IDs/codes must be reviewed first.
SET NAMES utf8mb4;
START TRANSACTION;

INSERT INTO int_system (system_id, system_code, system_name, enabled_flag)
SELECT 1, 'ERP', 'ERP系统', 1
WHERE NOT EXISTS (SELECT 1 FROM int_system WHERE system_id = 1);

INSERT INTO int_system (system_id, system_code, system_name, enabled_flag)
SELECT 2, 'MES', 'MES系统', 1
WHERE NOT EXISTS (SELECT 1 FROM int_system WHERE system_id = 2);

INSERT INTO md_customer (customer_id, customer_code, customer_name, status)
SELECT 1, 'CUST-001', '中海油测井服务公司', 'ENABLED'
WHERE NOT EXISTS (SELECT 1 FROM md_customer WHERE customer_id = 1);

INSERT INTO md_item_category (category_id, parent_id, category_code, category_name)
SELECT 2, NULL, 'CAT-MAT', '原材料'
WHERE NOT EXISTS (SELECT 1 FROM md_item_category WHERE category_code = 'CAT-MAT');

-- Reuse an existing PCS unit (the basic fixture uses ID 9001).
INSERT INTO md_uom (uom_code, uom_name, precision_scale)
SELECT 'PCS', '件', 0
WHERE NOT EXISTS (SELECT 1 FROM md_uom WHERE uom_code = 'PCS');

INSERT INTO md_item (item_id, item_code, item_name, category_id, uom_id, spec_model, item_type, status)
SELECT required_item.item_id, required_item.item_code, required_item.item_name,
       category.category_id, unit.uom_id, required_item.spec_model, 'MATERIAL', 'ENABLED'
FROM (
    SELECT 1001 AS item_id, 'M-LOG-FLANGE' AS item_code, '法兰连接盘' AS item_name, '测井工具法兰盘' AS spec_model
    UNION ALL SELECT 1002, 'M-LOG-PROBE-SHELL', '探头外壳', '测井探头外壳'
    UNION ALL SELECT 1003, 'M-LOG-PRESS-CYL', '压力筒', '测井压力筒'
    UNION ALL SELECT 1004, 'M-LOG-CONN-JOINT', '连接接头', '测井连接接头'
    UNION ALL SELECT 1005, 'M-LOG-THREAD-JOINT', '螺纹接头', '测井螺纹接头'
    UNION ALL SELECT 1006, 'M-LOG-CENTRALIZER', '中心定位器', '测井中心定位器'
    UNION ALL SELECT 1007, 'M-LOG-STAB-BLADE', '稳定器叶片', '测井稳定器叶片'
    UNION ALL SELECT 1008, 'M-LOG-SLIP-SEAT', '卡瓦座', '测井卡瓦座'
    UNION ALL SELECT 1009, 'M-LOG-TOP-SUB', '上接头', '测井上接头'
    UNION ALL SELECT 1010, 'M-LOG-BOP-SUB', '防喷接头', '测井防喷接头'
) AS required_item
JOIN md_item_category AS category ON category.category_code = 'CAT-MAT'
JOIN md_uom AS unit ON unit.uom_code = 'PCS'
WHERE NOT EXISTS (SELECT 1 FROM md_item existing WHERE existing.item_code = required_item.item_code);

COMMIT;
