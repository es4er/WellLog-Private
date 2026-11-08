package com.upc.wms.remote.rmi;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.math.BigDecimal;
import java.rmi.registry.LocateRegistry;
import java.rmi.registry.Registry;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(properties = {
        // 测试专用端口（不占用 RMI 默认 1099 / 1100）
        "rmi.server.registry-port=1098",
        "rmi.server.service-port=1107",
        "rmi.service.name=InventoryRmiQuery",
        "rmi.client.host=127.0.0.1",
        "rmi.client.registry-port=1098",
        "rmi.client.service-name=InventoryRmiQuery"
})
class InventoryRmiIntegrationTest {

    private static final String HOST = "127.0.0.1";
    private static final int REGISTRY_PORT = 1098;
    private static final String SERVICE_NAME = "InventoryRmiQuery";

    @Autowired
    private InventoryRmiClient inventoryRmiClient;

    @Autowired
    private InventoryRmiQueryImpl inventoryRmiQuery;

    @Test
    void queryInventoryWithDetail_realRmiCallReturnsDeserializedDto() throws Exception {
        // 1-2. Spring 测试容器启动时，Phase-1 Server 通过配置注入（rmi.server.registry-port=1098 /
        //       rmi.server.service-port=1107）创建真实 RMI Registry，并导出 InventoryRmiQueryImpl 绑定服务名
        Registry registry = LocateRegistry.getRegistry(HOST, REGISTRY_PORT);
        InventoryRmiQuery remoteQuery = (InventoryRmiQuery) registry.lookup(SERVICE_NAME);

        // 3-6. 确认获取的是 RMI 远程接口对象（动态代理即 RMI Stub），而不是直接使用服务端 InventoryRmiQueryImpl
        assertThat(remoteQuery).isInstanceOf(InventoryRmiQuery.class);
        assertThat(remoteQuery).isNotInstanceOf(InventoryRmiQueryImpl.class);
        assertThat(remoteQuery).isNotSameAs(inventoryRmiQuery);

        // 7-8. 通过客户端（RMI Stub）执行真实远程调用，验证返回 DTO 列表与 DEMO 数据
        List<RmiInventoryDetailDTO> dtos = inventoryRmiClient.queryInventoryWithDetail();

        List<RmiInventoryDetailDTO> demoList = dtos.stream()
                .filter(d -> "DEMO-MAT-001".equals(d.getItemCode()))
                .toList();
        assertThat(demoList).isNotEmpty();
        RmiInventoryDetailDTO demo = demoList.get(0);
        assertThat(demo.getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(demo.getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(demo.getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
        assertThat(demo.getInventoryId()).isNotNull();
        assertThat(demo.getWarehouseId()).isNotNull();
        assertThat(demo.getLocationId()).isNotNull();
        assertThat(demo.getItemId()).isNotNull();
        assertThat(demo.getItemName()).isNotNull();
        assertThat(demo.getOnhandQty()).isNotNull();
        assertThat(demo.getReservedQty()).isNotNull();
        assertThat(demo.getFrozenQty()).isNotNull();
        assertThat(demo.getInventoryStatus()).isNotNull();
    }
}
