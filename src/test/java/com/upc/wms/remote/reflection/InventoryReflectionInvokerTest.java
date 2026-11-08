package com.upc.wms.remote.reflection;

import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.stubbing.Answer;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.Collections;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class InventoryReflectionInvokerTest {

    private InventoryService inventoryService;
    private InventoryReflectionInvoker invoker;

    @BeforeEach
    void setUp() {
        inventoryService = mock(InventoryService.class);
        invoker = new InventoryReflectionInvoker(inventoryService);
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
    void invokeQueryInventoryWithDetail_returnsInventoryList() {
        List<InvInventoryDetailVO> expected = List.of(sampleDetail());
        when(inventoryService.queryInventoryWithDetail()).thenReturn(expected);

        List<InvInventoryDetailVO> result = invoker.invokeQueryInventoryWithDetail();

        assertThat(result).isNotNull().hasSize(1);
        assertThat(result.get(0).getInventoryId()).isEqualTo(1L);
    }

    @Test
    void invokeQueryInventoryWithDetail_returnsEmptyListWhenServiceReturnsEmpty() {
        when(inventoryService.queryInventoryWithDetail()).thenReturn(Collections.emptyList());

        List<InvInventoryDetailVO> result = invoker.invokeQueryInventoryWithDetail();

        assertThat(result).isNotNull().isEmpty();
    }

    @Test
    void invokeQueryInventoryWithDetail_invokesTargetMethodOnce() {
        when(inventoryService.queryInventoryWithDetail()).thenReturn(Collections.emptyList());

        invoker.invokeQueryInventoryWithDetail();

        verify(inventoryService, times(1)).queryInventoryWithDetail();
    }

    @Test
    void invokeQueryInventoryWithDetail_propagatesOriginalBusinessException() {
        when(inventoryService.queryInventoryWithDetail()).thenThrow(new IllegalStateException("库存查询失败"));

        IllegalStateException thrown = assertThrows(IllegalStateException.class,
                () -> invoker.invokeQueryInventoryWithDetail());

        assertThat(thrown).hasMessage("库存查询失败");
    }

    @Test
    void invokeQueryInventoryWithDetail_throwsWhenListElementTypeIsUnexpected() {
        Answer<Object> answer = invocation -> List.of((Object) "not-a-vo");
        when(inventoryService.queryInventoryWithDetail()).thenAnswer(answer);

        assertThatThrownBy(() -> invoker.invokeQueryInventoryWithDetail())
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("InvInventoryDetailVO");
    }
}
