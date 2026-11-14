package com.upc.wms.remote.ws.endpoint;

import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class InventoryWsEndpointTest {

    private final InventoryService inventoryService = mock(InventoryService.class);
    private final InventoryWsEndpoint endpoint = new InventoryWsEndpoint(inventoryService);

    @Test
    void queryInventoryWithDetail_returnsConvertedResponse() {
        List<InvInventoryDetailVO> inventoryDetailList = List.of(sampleVo());
        when(inventoryService.queryInventoryWithDetail()).thenReturn(inventoryDetailList);

        QueryInventoryWithDetailResponse response = endpoint.queryInventoryWithDetail(new QueryInventoryWithDetailRequest());

        assertThat(response.getInventoryDetail()).isNotNull().hasSize(1);
        assertThat(response.getInventoryDetail().get(0).getItemCode()).isEqualTo("DEMO-MAT-001");
        assertThat(response.getInventoryDetail().get(0).getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(response.getInventoryDetail().get(0).getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(response.getInventoryDetail().get(0).getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
    }

    @Test
    void queryInventoryWithDetail_emptyListReturnsEmptyResponse() {
        when(inventoryService.queryInventoryWithDetail()).thenReturn(List.of());

        QueryInventoryWithDetailResponse response = endpoint.queryInventoryWithDetail(new QueryInventoryWithDetailRequest());

        assertThat(response.getInventoryDetail()).isNotNull().isEmpty();
    }

    private InvInventoryDetailVO sampleVo() {
        InvInventoryDetailVO vo = new InvInventoryDetailVO();
        vo.setInventoryId(1L);
        vo.setWarehouseId(1L);
        vo.setLocationId(1L);
        vo.setItemId(1L);
        vo.setBatchId(1L);
        vo.setItemCode("DEMO-MAT-001");
        vo.setItemName("DEMO 物料");
        vo.setBatchNo("DEMO-BATCH-001");
        vo.setLocationCode("DEMO-A-01");
        vo.setOnhandQty(BigDecimal.valueOf(30));
        vo.setAvailableQty(BigDecimal.valueOf(20));
        vo.setReservedQty(BigDecimal.ZERO);
        vo.setFrozenQty(BigDecimal.ZERO);
        vo.setInventoryStatus("AVAILABLE");
        vo.setLastTxnAt(LocalDateTime.of(2026, 11, 8, 10, 15, 30));
        return vo;
    }
}
