package com.upc.wms.dashboard;

import java.math.BigDecimal;
import java.util.List;

/** Read-only operational facts. Quantities with different units are never added together. */
public record OperationsScreenSnapshot(
        String generatedAt, Long warehouseId, String warehouseName, String range,
        Period period, List<Warehouse> warehouses, Summary summary,
        List<TrendPoint> trend, List<Zone> zones, List<QueueItem> workQueue,
        List<Alert> alerts, List<Movement> movements, List<ItemActivity> topItems) {
    public record Period(String startDate, String endDate, String label, boolean historical) {}
    public record Warehouse(long id, String code, String name) {}
    public record Summary(long itemCount, long inventoryRecords, long usableLocations,
                          long occupiedLocations, long blockedLocations, long frozenLocations,
                          BigDecimal utilization, long pendingInbound, long pendingOutbound,
                          long pendingInspection, long openAlerts, long inboundMovements,
                          long outboundMovements) {}
    public record TrendPoint(String date, long inbound, long outbound) {}
    public record Location(long id, String code, boolean occupied, boolean blocked,
                           boolean frozen, long stockRecords, long itemCount) {}
    public record Zone(long id, long warehouseId, String code, String name, String type,
                       long usableLocations, long occupiedLocations, long stockRecords,
                       BigDecimal utilization, List<Location> locations) {}
    public record QueueItem(String key, String label, long value, String tone) {}
    public record Alert(long id, String itemCode, String itemName, String type, String createdAt) {}
    public record Movement(long id, String number, String type, String itemCode, String itemName,
                           BigDecimal quantity, String unit, String locationCode, String operatedAt) {}
    public record ItemActivity(String code, String name, long movements) {}
}
