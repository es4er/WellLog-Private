package com.upc.wms.remote.reflection;

import com.upc.wms.WmsApplication;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.math.BigDecimal;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(classes = WmsApplication.class)
class InventoryReflectionInvokerIntegrationTest {

    @Autowired
    private InventoryReflectionInvoker inventoryReflectionInvoker;

    @Test
    void invokeQueryInventoryWithDetail_queriesRealInventoryForDemoMaterial() {
        List<InvInventoryDetailVO> result = inventoryReflectionInvoker.invokeQueryInventoryWithDetail();

        List<InvInventoryDetailVO> targetList = result.stream()
                .filter(vo -> "DEMO-MAT-001".equals(vo.getItemCode()))
                .toList();

        assertThat(targetList).isNotEmpty();

        InvInventoryDetailVO target = targetList.get(0);

        assertThat(target.getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(target.getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(target.getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
    }
}
