package com.upc.wms.remote.ws.dto;

import com.upc.wms.remote.ws.adapter.LocalDateTimeAdapter;
import jakarta.xml.bind.annotation.XmlAccessType;
import jakarta.xml.bind.annotation.XmlAccessorType;
import jakarta.xml.bind.annotation.XmlElement;
import jakarta.xml.bind.annotation.XmlRootElement;
import jakarta.xml.bind.annotation.adapters.XmlJavaTypeAdapter;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * Web Service 传输用的库存明细 DTO。
 * 与 InvInventoryDetailVO 字段一一对应，使用 Jakarta JAXB 注解，
 * LocalDateTime 通过 XmlAdapter 转换为 xs:dateTime，BigDecimal 保持为 xs:decimal。
 */
@XmlAccessorType(XmlAccessType.FIELD)
@XmlRootElement(name = "inventoryDetail", namespace = "http://ws.remote.wms.upc.com/")
public class WsInventoryDetailDTO {

    @XmlElement(name = "inventoryId", namespace = "http://ws.remote.wms.upc.com/")
    private Long inventoryId;

    @XmlElement(name = "warehouseId", namespace = "http://ws.remote.wms.upc.com/")
    private Long warehouseId;

    @XmlElement(name = "locationId", namespace = "http://ws.remote.wms.upc.com/")
    private Long locationId;

    @XmlElement(name = "itemId", namespace = "http://ws.remote.wms.upc.com/")
    private Long itemId;

    @XmlElement(name = "batchId", namespace = "http://ws.remote.wms.upc.com/")
    private Long batchId;

    @XmlElement(name = "itemCode", namespace = "http://ws.remote.wms.upc.com/")
    private String itemCode;

    @XmlElement(name = "itemName", namespace = "http://ws.remote.wms.upc.com/")
    private String itemName;

    @XmlElement(name = "batchNo", namespace = "http://ws.remote.wms.upc.com/")
    private String batchNo;

    @XmlElement(name = "locationCode", namespace = "http://ws.remote.wms.upc.com/")
    private String locationCode;

    @XmlElement(name = "onhandQty", namespace = "http://ws.remote.wms.upc.com/")
    private BigDecimal onhandQty;

    @XmlElement(name = "availableQty", namespace = "http://ws.remote.wms.upc.com/")
    private BigDecimal availableQty;

    @XmlElement(name = "reservedQty", namespace = "http://ws.remote.wms.upc.com/")
    private BigDecimal reservedQty;

    @XmlElement(name = "frozenQty", namespace = "http://ws.remote.wms.upc.com/")
    private BigDecimal frozenQty;

    @XmlElement(name = "inventoryStatus", namespace = "http://ws.remote.wms.upc.com/")
    private String inventoryStatus;

    @XmlJavaTypeAdapter(type = LocalDateTime.class, value = LocalDateTimeAdapter.class)
    @XmlElement(name = "lastTxnAt", namespace = "http://ws.remote.wms.upc.com/")
    private LocalDateTime lastTxnAt;

    public Long getInventoryId() {
        return inventoryId;
    }

    public void setInventoryId(Long inventoryId) {
        this.inventoryId = inventoryId;
    }

    public Long getWarehouseId() {
        return warehouseId;
    }

    public void setWarehouseId(Long warehouseId) {
        this.warehouseId = warehouseId;
    }

    public Long getLocationId() {
        return locationId;
    }

    public void setLocationId(Long locationId) {
        this.locationId = locationId;
    }

    public Long getItemId() {
        return itemId;
    }

    public void setItemId(Long itemId) {
        this.itemId = itemId;
    }

    public Long getBatchId() {
        return batchId;
    }

    public void setBatchId(Long batchId) {
        this.batchId = batchId;
    }

    public String getItemCode() {
        return itemCode;
    }

    public void setItemCode(String itemCode) {
        this.itemCode = itemCode;
    }

    public String getItemName() {
        return itemName;
    }

    public void setItemName(String itemName) {
        this.itemName = itemName;
    }

    public String getBatchNo() {
        return batchNo;
    }

    public void setBatchNo(String batchNo) {
        this.batchNo = batchNo;
    }

    public String getLocationCode() {
        return locationCode;
    }

    public void setLocationCode(String locationCode) {
        this.locationCode = locationCode;
    }

    public BigDecimal getOnhandQty() {
        return onhandQty;
    }

    public void setOnhandQty(BigDecimal onhandQty) {
        this.onhandQty = onhandQty;
    }

    public BigDecimal getAvailableQty() {
        return availableQty;
    }

    public void setAvailableQty(BigDecimal availableQty) {
        this.availableQty = availableQty;
    }

    public BigDecimal getReservedQty() {
        return reservedQty;
    }

    public void setReservedQty(BigDecimal reservedQty) {
        this.reservedQty = reservedQty;
    }

    public BigDecimal getFrozenQty() {
        return frozenQty;
    }

    public void setFrozenQty(BigDecimal frozenQty) {
        this.frozenQty = frozenQty;
    }

    public String getInventoryStatus() {
        return inventoryStatus;
    }

    public void setInventoryStatus(String inventoryStatus) {
        this.inventoryStatus = inventoryStatus;
    }

    public LocalDateTime getLastTxnAt() {
        return lastTxnAt;
    }

    public void setLastTxnAt(LocalDateTime lastTxnAt) {
        this.lastTxnAt = lastTxnAt;
    }
}
