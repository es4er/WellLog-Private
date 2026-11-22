package com.upc.wms.dashboard;

import com.upc.wms.common.BusinessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.sql.Timestamp;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static com.upc.wms.dashboard.OperationsScreenSnapshot.*;

@Service
public class OperationsScreenService {
    public static final ZoneId ZONE = ZoneId.of("Asia/Shanghai");
    private final JdbcTemplate jdbc;

    public OperationsScreenService(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    public static void validateSelection(Long warehouseId, String range) {
        if (warehouseId != null && warehouseId <= 0) {
            throw new BusinessException(400, "请选择有效仓库");
        }
        if (!List.of("latest", "7d", "30d").contains(range == null ? "" : range)) {
            throw new BusinessException(400, "时间范围仅支持 latest、7d、30d");
        }
    }

    @Transactional(readOnly = true)
    public OperationsScreenSnapshot snapshot(Long warehouseId, String range) {
        validateSelection(warehouseId, range);
        List<Warehouse> warehouses = jdbc.query("""
                SELECT warehouse_id, warehouse_code, warehouse_name FROM wh_warehouse
                WHERE status='ENABLED' ORDER BY warehouse_id
                """, (rs, n) -> new Warehouse(rs.getLong(1), rs.getString(2), rs.getString(3)));
        String warehouseName = "全部仓库";
        if (warehouseId != null) {
            warehouseName = warehouses.stream().filter(w -> w.id() == warehouseId)
                    .findFirst().orElseThrow(() -> new BusinessException(404, "仓库不存在或已停用")).name();
        }

        LocalDate today = LocalDate.now(ZONE);
        LocalDate end = today;
        if ("latest".equals(range)) {
            Timestamp latest = jdbc.queryForObject("SELECT MAX(t.operated_at) FROM inv_transaction t WHERE 1=1"
                    + filter("t", warehouseId), Timestamp.class, args(warehouseId));
            if (latest != null && !latest.toLocalDateTime().toLocalDate().isAfter(today)) {
                end = latest.toLocalDateTime().toLocalDate();
            }
        }
        LocalDate start = end.minusDays("30d".equals(range) ? 29 : 6);
        Object[] periodArgs = periodArgs(start, end, warehouseId);
        List<Map<String, Object>> daily = jdbc.queryForList("""
                SELECT DATE(t.operated_at) AS day,
                  SUM(CASE WHEN t.business_type='INBOUND' THEN 1 ELSE 0 END) AS inbound,
                  SUM(CASE WHEN t.business_type='OUTBOUND' THEN 1 ELSE 0 END) AS outbound
                FROM inv_transaction t WHERE t.operated_at>=? AND t.operated_at<?
                """ + filter("t", warehouseId) + " GROUP BY DATE(t.operated_at)", periodArgs);
        Map<String, Map<String, Object>> byDay = new LinkedHashMap<>();
        daily.forEach(row -> byDay.put(row.get("day").toString(), row));
        List<TrendPoint> trend = new ArrayList<>();
        for (LocalDate day = start; !day.isAfter(end); day = day.plusDays(1)) {
            Map<String, Object> row = byDay.get(day.toString());
            trend.add(new TrendPoint(day.toString(), number(row, "inbound"), number(row, "outbound")));
        }

        List<Zone> zones = zones(warehouseId);
        long usable = zones.stream().mapToLong(Zone::usableLocations).sum();
        long occupied = zones.stream().mapToLong(Zone::occupiedLocations).sum();
        long blocked = zones.stream().flatMap(z -> z.locations().stream()).filter(Location::blocked).count();
        long frozen = zones.stream().flatMap(z -> z.locations().stream()).filter(Location::frozen).count();
        Map<String, Object> inventory = jdbc.queryForMap("""
                SELECT COUNT(*) AS stock_records, COUNT(DISTINCT i.item_id) AS items
                FROM inv_inventory i WHERE i.onhand_qty>0
                """ + filter("i", warehouseId), args(warehouseId));
        long pendingInbound = count("SELECT COUNT(*) FROM rec_receipt_order r WHERE r.receipt_status NOT IN ('STORED','CANCELLED','CANCELED')", "r", warehouseId);
        long pendingOutbound = count("SELECT COUNT(*) FROM out_order o WHERE o.outbound_status NOT IN ('COMPLETED','SHIPPED','CANCELLED','CANCELED')", "o", warehouseId);
        long pendingInspection = count("SELECT COUNT(*) FROM qua_inspection_order q JOIN rec_receipt_order r ON r.receipt_id=q.receipt_id WHERE q.inspection_status<>'CLOSED'", "r", warehouseId);
        long openAlerts = count("SELECT COUNT(*) FROM inv_alert_record a WHERE a.alert_status='OPEN'", "a", warehouseId);
        Summary summary = new Summary(number(inventory, "items"), number(inventory, "stock_records"),
                usable, occupied, blocked, frozen, percentage(occupied, usable), pendingInbound,
                pendingOutbound, pendingInspection, openAlerts,
                trend.stream().mapToLong(TrendPoint::inbound).sum(), trend.stream().mapToLong(TrendPoint::outbound).sum());

        List<QueueItem> queue = List.of(
                new QueueItem("inspection", "待质检", pendingInspection, "purple"),
                new QueueItem("putaway", "待上架", count("SELECT COUNT(*) FROM rec_receipt_order r WHERE r.receipt_status='INSPECTED'", "r", warehouseId), "cyan"),
                new QueueItem("pending-pick", "待拣货", count("SELECT COUNT(*) FROM out_order o WHERE o.outbound_status='PENDING_PICK'", "o", warehouseId), "blue"),
                new QueueItem("picking", "拣货中", count("SELECT COUNT(*) FROM out_order o WHERE o.outbound_status='PICKING'", "o", warehouseId), "green"),
                new QueueItem("handover", "待交接", count("SELECT COUNT(*) FROM out_order o WHERE o.outbound_status='PENDING_HANDOVER'", "o", warehouseId), "gold"),
                new QueueItem("exception", "出库异常", count("SELECT COUNT(*) FROM out_order o WHERE o.outbound_status IN ('EXCEPTION','SHORTAGE_HOLD')", "o", warehouseId), "red"));

        List<Alert> alerts = jdbc.query("""
                SELECT a.alert_id, m.item_code, m.item_name, a.alert_type, a.created_at
                FROM inv_alert_record a JOIN md_item m ON m.item_id=a.item_id
                WHERE a.alert_status='OPEN'
                """ + filter("a", warehouseId) + " ORDER BY a.created_at DESC,a.alert_id DESC LIMIT 5",
                (rs, n) -> new Alert(rs.getLong(1), rs.getString(2), rs.getString(3), rs.getString(4), time(rs.getTimestamp(5))), args(warehouseId));
        List<Movement> movements = jdbc.query("""
                SELECT t.transaction_id,t.transaction_no,t.business_type,m.item_code,m.item_name,
                  t.change_qty,u.uom_name,l.location_code,t.operated_at
                FROM inv_transaction t JOIN md_item m ON m.item_id=t.item_id
                LEFT JOIN md_uom u ON u.uom_id=m.uom_id
                LEFT JOIN wh_location l ON l.location_id=t.location_id WHERE 1=1
                """ + filter("t", warehouseId) + " ORDER BY t.operated_at DESC,t.transaction_id DESC LIMIT 7",
                (rs, n) -> new Movement(rs.getLong(1), rs.getString(2), rs.getString(3), rs.getString(4), rs.getString(5),
                        rs.getBigDecimal(6), rs.getString(7), rs.getString(8), time(rs.getTimestamp(9))), args(warehouseId));
        List<ItemActivity> topItems = jdbc.query("""
                SELECT m.item_code,m.item_name,COUNT(*) AS movements
                FROM inv_transaction t JOIN md_item m ON m.item_id=t.item_id
                WHERE t.operated_at>=? AND t.operated_at<?
                """ + filter("t", warehouseId) + " GROUP BY m.item_id,m.item_code,m.item_name ORDER BY movements DESC,m.item_code LIMIT 5",
                (rs, n) -> new ItemActivity(rs.getString(1), rs.getString(2), rs.getLong(3)), periodArgs);

        String label = "latest".equals(range) ? "最近业务 7 日" : "30d".equals(range) ? "近 30 天" : "近 7 天";
        return new OperationsScreenSnapshot(ZonedDateTime.now(ZONE).format(DateTimeFormatter.ISO_OFFSET_DATE_TIME),
                warehouseId, warehouseName, range, new Period(start.toString(), end.toString(), label, end.isBefore(today)),
                warehouses, summary, trend, zones, queue, alerts, movements, topItems);
    }

    private List<Zone> zones(Long warehouseId) {
        List<Map<String, Object>> rows = jdbc.queryForList("""
                SELECT z.zone_id,z.warehouse_id,z.zone_code,z.zone_name,z.zone_type,
                  l.location_id,l.location_code,l.location_status,
                  COALESCE(s.stock_records,0) AS stock_records,
                  COALESCE(s.items,0) AS items,COALESCE(s.frozen,0) AS frozen
                FROM wh_zone z LEFT JOIN wh_location l ON l.zone_id=z.zone_id
                LEFT JOIN (
                  SELECT location_id,COUNT(*) AS stock_records,COUNT(DISTINCT item_id) AS items,
                    MAX(CASE WHEN frozen_qty>0 THEN 1 ELSE 0 END) AS frozen
                  FROM inv_inventory WHERE onhand_qty>0 GROUP BY location_id
                ) s ON s.location_id=l.location_id
                WHERE z.status='ENABLED'
                """ + filter("z", warehouseId) + " ORDER BY z.zone_id,l.location_code", args(warehouseId));
        Map<Long, List<Map<String, Object>>> groups = new LinkedHashMap<>();
        rows.forEach(row -> groups.computeIfAbsent(number(row, "zone_id"), k -> new ArrayList<>()).add(row));
        List<Zone> result = new ArrayList<>();
        for (List<Map<String, Object>> group : groups.values()) {
            Map<String, Object> first = group.get(0);
            List<Location> locations = group.stream().filter(r -> r.get("location_id") != null).map(r ->
                    new Location(number(r, "location_id"), text(r, "location_code"), number(r, "stock_records") > 0,
                            "DISABLED".equals(text(r, "location_status")), number(r, "frozen") > 0,
                            number(r, "stock_records"), number(r, "items"))).toList();
            long usable = locations.stream().filter(l -> !l.blocked()).count();
            long occupied = locations.stream().filter(l -> !l.blocked() && l.occupied()).count();
            result.add(new Zone(number(first, "zone_id"), number(first, "warehouse_id"), text(first, "zone_code"),
                    text(first, "zone_name"), text(first, "zone_type"), usable, occupied,
                    locations.stream().mapToLong(Location::stockRecords).sum(), percentage(occupied, usable), locations));
        }
        return result;
    }

    private long count(String sql, String alias, Long id) {
        Long value = jdbc.queryForObject(sql + filter(alias, id), Long.class, args(id));
        return value == null ? 0 : value;
    }
    private static String filter(String alias, Long id) { return id == null ? "" : " AND " + alias + ".warehouse_id=?"; }
    private static Object[] args(Long id) { return id == null ? new Object[0] : new Object[]{id}; }
    private static Object[] periodArgs(LocalDate start, LocalDate end, Long id) {
        List<Object> args = new ArrayList<>(List.of(Timestamp.valueOf(start.atStartOfDay()), Timestamp.valueOf(end.plusDays(1).atStartOfDay())));
        if (id != null) args.add(id);
        return args.toArray();
    }
    static BigDecimal percentage(long value, long total) {
        return total == 0 ? BigDecimal.ZERO : BigDecimal.valueOf(value).multiply(BigDecimal.valueOf(100))
                .divide(BigDecimal.valueOf(total), 1, RoundingMode.HALF_UP);
    }
    private static long number(Map<String, Object> row, String key) {
        Object value = row == null ? null : row.get(key);
        return value instanceof Number n ? n.longValue() : 0;
    }
    private static String text(Map<String, Object> row, String key) { return row.get(key) == null ? "" : row.get(key).toString(); }
    private static String time(Timestamp value) { return value == null ? "" : value.toLocalDateTime().toString(); }
}
