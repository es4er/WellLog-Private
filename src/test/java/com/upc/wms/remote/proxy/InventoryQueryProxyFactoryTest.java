package com.upc.wms.remote.proxy;

import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class InventoryQueryProxyFactoryTest {

    private InventoryService inventoryService;
    private InventoryQueryProxyFactory factory;
    private InventoryService proxy;

    @BeforeEach
    void setUp() {
        inventoryService = mock(InventoryService.class);
        factory = new InventoryQueryProxyFactory(inventoryService);
        proxy = factory.create();
    }

    @Test
    void create_returnsProxyImplementingInventoryService() {
        assertThat(proxy).isNotNull();
        assertThat(proxy).isInstanceOf(InventoryService.class);
    }

    @Test
    void create_returnsTargetResultThroughProxy() {
        List<InvInventoryDetailVO> expected = List.of(sampleDetail());
        when(inventoryService.queryInventoryWithDetail()).thenReturn(expected);

        List<InvInventoryDetailVO> result = proxy.queryInventoryWithDetail();

        assertThat(result).isNotNull().hasSize(1);
        assertThat(result.get(0).getInventoryId()).isEqualTo(1L);
        verify(inventoryService, times(1)).queryInventoryWithDetail();
    }

    @Test
    void create_rejectsNullTarget() {
        assertThatThrownBy(() -> new InventoryQueryProxyFactory(null))
                .isInstanceOf(IllegalArgumentException.class);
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
}
