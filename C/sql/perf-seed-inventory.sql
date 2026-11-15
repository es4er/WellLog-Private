-- =============================================================================
-- 成员 C 性能压测造数脚本（库存查询场景）
-- 目标：为 /inventory/list-with-detail 压测提供足够数据量，避免只有 1 条样例库存
--       导致缓存/读写分离/负载均衡的性能差异看不出来。
--
-- 前置条件：
--   1. 已按 infra/README.md 启动 MySQL 并执行过 10-schema.sql、90-demo-seed.sql；
--   2. 种子数据已存在：仓库 9001、库区 9001、分类 9001、计量单位 9001、供应商 9001。
--
-- 数据规模（ID 段 10001 起，与种子 9001 段隔离，可重复执行）：
--   库位 wh_location   2000 条（10001 ~ 12000）
--   物料 md_item         500 条（10001 ~ 10500）
--   批次 md_batch       500 条（10001 ~ 10500）
--   库存 inv_inventory 2000 条（10001 ~ 12000）
--
-- 说明：
--   * 脚本可重复执行：先按 ID 段清理旧压测数据，再重新插入；
--   * 库存唯一键 (warehouse_id, location_id, item_id, batch_id) 不重复；
--   * 数量用取模生成确定性值，不使用 RAND()，保证每次造数结果一致，便于前后对比。
-- =============================================================================

SET NAMES utf8mb4;
-- 递归 CTE 默认深度上限 1000，这里要生成 2000 行，先调大会话上限
SET SESSION cte_max_recursion_depth = 100000;
START TRANSACTION;

-- -----------------------------------------------------------------------------
-- 0. 清理旧压测数据（外键约束：先删库存，再删批次 / 物料 / 库位）
-- -----------------------------------------------------------------------------
DELETE FROM inv_inventory WHERE inventory_id >= 10001;
DELETE FROM md_batch       WHERE batch_id   >= 10001;
DELETE FROM md_item        WHERE item_id    >= 10001;
DELETE FROM wh_location    WHERE location_id >= 10001;

-- -----------------------------------------------------------------------------
-- 1. 2000 个压测库位（挂在种子库区 9001 下）
--    MySQL 语序：INSERT ... WITH RECURSIVE ... SELECT ...
-- -----------------------------------------------------------------------------
INSERT INTO wh_location
    (location_id, zone_id, location_code, location_name, capacity_qty, location_status)
WITH RECURSIVE seq2000 AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq2000 WHERE n < 2000
)
SELECT
    10000 + n,
    9001,
    CONCAT('PERF-A-', LPAD(n, 4, '0')),
    CONCAT('压测库位 ', n),
    1000.000,
    'AVAILABLE'
FROM seq2000;

-- -----------------------------------------------------------------------------
-- 2. 500 个压测物料（分类 9001、计量单位 9001 来自种子）
-- -----------------------------------------------------------------------------
INSERT INTO md_item
    (item_id, item_code, item_name, category_id, uom_id, item_type, standard_cost, status)
WITH RECURSIVE seq500 AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq500 WHERE n < 500
)
SELECT
    10000 + n,
    CONCAT('PERF-MAT-', LPAD(n, 4, '0')),
    CONCAT('压测物料 ', n),
    9001,
    9001,
    'PART',
    10.0000,
    'ENABLED'
FROM seq500;

-- -----------------------------------------------------------------------------
-- 3. 500 个压测批次（一一对应物料 10001~10500，供应商 9001 来自种子）
-- -----------------------------------------------------------------------------
INSERT INTO md_batch
    (batch_id, item_id, batch_no, supplier_id, quality_status)
WITH RECURSIVE seq500 AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq500 WHERE n < 500
)
SELECT
    10000 + n,
    10000 + n,
    CONCAT('PERF-BATCH-', LPAD(n, 4, '0')),
    9001,
    'QUALIFIED'
FROM seq500;

-- -----------------------------------------------------------------------------
-- 4. 2000 条库存：每行一个独立库位，物料/批次在 500 个范围内轮换
--    可用数量 = 100 + (n MOD 400)，账面数量与可用数量一致，无预留/冻结。
-- -----------------------------------------------------------------------------
INSERT INTO inv_inventory
    (inventory_id, warehouse_id, location_id, item_id, batch_id,
     onhand_qty, available_qty, reserved_qty, frozen_qty, inventory_status, version)
WITH RECURSIVE seq2000 AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq2000 WHERE n < 2000
)
SELECT
    10000 + n,
    9001,
    10000 + n,
    10000 + ((n - 1) MOD 500) + 1,
    10000 + ((n - 1) MOD 500) + 1,
    100 + (n MOD 400),
    100 + (n MOD 400),
    0,
    0,
    'AVAILABLE',
    0
FROM seq2000;

COMMIT;

-- -----------------------------------------------------------------------------
-- 5. 校验（执行后应看到库存总数约为 2001：1 条种子 + 2000 条压测）
-- -----------------------------------------------------------------------------
SELECT COUNT(*) AS inventory_total FROM inv_inventory;
SELECT COUNT(*) AS perf_inventory  FROM inv_inventory WHERE inventory_id >= 10001;
-- （注：内容由AI生成）
