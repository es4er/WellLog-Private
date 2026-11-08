-- Synthetic fixtures for a fresh local WellLog demonstration database.
SET NAMES utf8mb4;
START TRANSACTION;

INSERT INTO sys_user (user_id, user_code, user_name, password_hash, dept_name)
VALUES (9001, 'welllog-demo', '演示仓管员', SHA2('welllog-demo-only', 256), '演示仓储组');

INSERT INTO sys_role (role_id, role_code, role_name)
VALUES (9001, 'WAREHOUSE', '仓管员');

INSERT INTO sys_permission
    (permission_id, permission_code, permission_name, resource_type, resource_path, permission_group)
VALUES
    (9001, 'warehouse:inbound:view', '查看收货上架', 'MENU', '/warehouse-receiving', '仓库管理'),
    (9002, 'warehouse:inventory:view', '查看库存数据', 'DATA', '/warehouse/inventory', '仓库管理'),
    (9003, 'inventory:stock:view', '库存余额查询', 'MENU', '/inventory/stock', '库存控制');

INSERT INTO sys_user_role (user_id, role_id) VALUES (9001, 9001);
INSERT INTO sys_role_permission (role_id, permission_id)
VALUES (9001, 9001), (9001, 9002), (9001, 9003);

INSERT INTO wh_warehouse (warehouse_id, warehouse_code, warehouse_name)
VALUES (9001, 'DEMO-WH', '演示仓库');

INSERT INTO wh_zone (zone_id, warehouse_id, zone_code, zone_name)
VALUES (9001, 9001, 'DEMO-A', '演示库区');

INSERT INTO wh_location (location_id, zone_id, location_code, location_name, capacity_qty)
VALUES (9001, 9001, 'DEMO-A-01', '演示库位 A-01', 100);

INSERT INTO md_item_category (category_id, category_code, category_name)
VALUES (9001, 'DEMO-PART', '演示备件');

INSERT INTO md_uom (uom_id, uom_code, uom_name, precision_scale)
VALUES (9001, 'PCS', '件', 0);

INSERT INTO md_item (item_id, item_code, item_name, category_id, uom_id, item_type, standard_cost)
VALUES (9001, 'DEMO-MAT-001', '演示密封圈', 9001, 9001, 'PART', 12.50);

INSERT INTO md_supplier (supplier_id, supplier_code, supplier_name)
VALUES (9001, 'DEMO-SUP', '演示供应商');

INSERT INTO md_batch (batch_id, item_id, batch_no, supplier_id, quality_status)
VALUES (9001, 9001, 'DEMO-BATCH-001', 9001, 'QUALIFIED');

INSERT INTO inv_inventory
    (inventory_id, warehouse_id, location_id, item_id, batch_id, onhand_qty, available_qty)
VALUES (9001, 9001, 9001, 9001, 9001, 20, 20);

-- Five units have passed inspection and are awaiting confirmation.
INSERT INTO rec_receipt_order
    (receipt_id, receipt_no, supplier_id, warehouse_id, arrived_at, received_by, receipt_status)
VALUES (9001, 'DEMO-REC-001', 9001, 9001, '2026-01-01 09:00:00', 9001, 'INSPECTED');

INSERT INTO rec_receipt_line
    (receipt_line_id, receipt_id, item_id, batch_id, received_qty, inspected_qty, line_status)
VALUES (9001, 9001, 9001, 9001, 5, 5, 'INSPECTED');

INSERT INTO qua_inspection_order
    (inspection_id, inspection_no, receipt_id, inspected_by, inspected_at, inspection_result, inspection_status)
VALUES (9001, 'DEMO-QA-001', 9001, 9001, '2026-01-01 10:00:00', 'QUALIFIED', 'CLOSED');

INSERT INTO qua_inspection_line
    (inspection_line_id, inspection_id, receipt_line_id, item_id, batch_id, inspected_qty, qualified_qty, line_result)
VALUES (9001, 9001, 9001, 9001, 9001, 5, 5, 'QUALIFIED');

INSERT INTO in_inbound_order (inbound_id, inbound_no, receipt_id, warehouse_id, inbound_by, inbound_status)
VALUES (9001, 'DEMO-IN-001', 9001, 9001, 9001, 'DRAFT');

COMMIT;
