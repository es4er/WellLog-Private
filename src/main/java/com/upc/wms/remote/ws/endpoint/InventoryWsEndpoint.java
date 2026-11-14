package com.upc.wms.remote.ws.endpoint;

import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.springframework.ws.server.endpoint.annotation.Endpoint;
import org.springframework.ws.server.endpoint.annotation.PayloadRoot;
import org.springframework.ws.server.endpoint.annotation.RequestPayload;
import org.springframework.ws.server.endpoint.annotation.ResponsePayload;

import java.util.ArrayList;
import java.util.List;

/**
 * SOAP 服务端 Endpoint：暴露库存查询能力。
 * 仅调用 InventoryService.queryInventoryWithDetail()，只读查询，不触碰任何写入方法。
 */
@Endpoint
public class InventoryWsEndpoint {

    private final InventoryService inventoryService;

    public InventoryWsEndpoint(InventoryService inventoryService) {
        this.inventoryService = inventoryService;
    }

    @PayloadRoot(localPart = "queryInventoryWithDetailRequest", namespace = "http://ws.remote.wms.upc.com/")
    @ResponsePayload
    public QueryInventoryWithDetailResponse queryInventoryWithDetail(@RequestPayload QueryInventoryWithDetailRequest request) {
        List<InvInventoryDetailVO> inventoryDetailList = inventoryService.queryInventoryWithDetail();
        List<WsInventoryDetailDTO> result = new ArrayList<>();
        if (inventoryDetailList != null) {
            for (InvInventoryDetailVO vo : inventoryDetailList) {
                WsInventoryDetailDTO dto = new WsInventoryDetailDTO();
                dto.setInventoryId(vo.getInventoryId());
                dto.setWarehouseId(vo.getWarehouseId());
                dto.setLocationId(vo.getLocationId());
                dto.setItemId(vo.getItemId());
                dto.setBatchId(vo.getBatchId());
                dto.setItemCode(vo.getItemCode());
                dto.setItemName(vo.getItemName());
                dto.setBatchNo(vo.getBatchNo());
                dto.setLocationCode(vo.getLocationCode());
                dto.setOnhandQty(vo.getOnhandQty());
                dto.setAvailableQty(vo.getAvailableQty());
                dto.setReservedQty(vo.getReservedQty());
                dto.setFrozenQty(vo.getFrozenQty());
                dto.setInventoryStatus(vo.getInventoryStatus());
                dto.setLastTxnAt(vo.getLastTxnAt());
                result.add(dto);
            }
        }
        return new QueryInventoryWithDetailResponse(result);
    }
}
