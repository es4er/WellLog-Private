package com.upc.wms.remote.rmi;

import lombok.Data;

import java.io.Serializable;
import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * RMI 传输用的库存明细 DTO。
 * 与原 InvInventoryDetailVO 字段一一对应，实现 Serializable，供 RMI 调用链路序列化传输。
 */
@Data
@SuppressWarnings("serial")
public class RmiInventoryDetailDTO implements Serializable {

    private static final long serialVersionUID = 1L;

    private Long inventoryId;
    private Long warehouseId;
    private Long locationId;
    private Long itemId;
    private Long batchId;

    private String itemCode;
    private String itemName;
    private String batchNo;
    private String locationCode;
    private String inventoryStatus;

    private BigDecimal onhandQty;
    private BigDecimal availableQty;
    private BigDecimal reservedQty;
    private BigDecimal frozenQty;

    private LocalDateTime lastTxnAt;
}
