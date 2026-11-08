package com.upc.wms.remote.proxy;

import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.lang.reflect.Proxy;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.Collections;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class InventoryServiceInvocationHandlerTest {

    private InventoryService inventoryService;
    private InventoryService proxy;

    @BeforeEach
    void setUp() {
        inventoryService = mock(InventoryService.class);
        InventoryServiceInvocationHandler handler = new InventoryServiceInvocationHandler(inventoryService);
        proxy = (InventoryService) Proxy.newProxyInstance(
                InventoryService.class.getClassLoader(),
                new Class<?>[]{InventoryService.class},
                handler);
    }

    private InvInventoryDetailVO sampleDetail() {
        InvInventoryDetailVO vo = new InvInventoryDetailVO();
        vo.setInventoryId(1L);
        vo.setWarehouseId(1L);
        vo.setLocationId(10L);
        vo.setItemId(100L);
        vo.setBatchId(1001L);
        vo.setItemCode("IT-001");
        vo.setItemName("物料001");
        vo.setBatchNo("B20261101001");
        vo.setLocationCode("LOC-01");
        vo.setOnhandQty(new BigDecimal("10"));
        vo.setAvailableQty(new BigDecimal("10"));
        vo.setReservedQty(BigDecimal.ZERO);
        vo.setFrozenQty(BigDecimal.ZERO);
        vo.setInventoryStatus("AVAILABLE");
        vo.setLastTxnAt(LocalDateTime.now());
        return vo;
    }

    @Test
    void queryInventoryWithDetail_returnsInventoryList() {
        List<InvInventoryDetailVO> expected = List.of(sampleDetail());
        when(inventoryService.queryInventoryWithDetail()).thenReturn(expected);

        List<InvInventoryDetailVO> result = proxy.queryInventoryWithDetail();

        assertThat(result).isNotNull().hasSize(1);
        assertThat(result.get(0).getInventoryId()).isEqualTo(1L);
        assertThat(result.get(0).getItemCode()).isEqualTo("IT-001");
    }

    @Test
    void queryInventoryWithDetail_invokesTargetMethodOnce() {
        when(inventoryService.queryInventoryWithDetail()).thenReturn(Collections.emptyList());

        proxy.queryInventoryWithDetail();

        verify(inventoryService, times(1)).queryInventoryWithDetail();
    }

    @Test
    void queryInventoryWithDetail_propagatesOriginalBusinessException() {
        when(inventoryService.queryInventoryWithDetail()).thenThrow(new IllegalStateException("库存查询失败"));

        assertThatThrownBy(() -> proxy.queryInventoryWithDetail())
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("库存查询失败");
    }

    @Test
    void handlerRejectsNullTarget() {
        assertThatThrownBy(() -> new InventoryServiceInvocationHandler(null))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
