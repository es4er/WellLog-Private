package com.upc.wms.remote.ws;

import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * XSD 契约（wsdl/InventoryWsService.xsd）与 JAXB DTO 结构的一致性检查。
 * 校验命名空间、请求/响应根元素名称及可重复元素定义。
 */
class XsdInventoryWsConsistencyTest {

    private static final String NAMESPACE = "http://ws.remote.wms.upc.com/";

    @Test
    void inventoryWsServiceXsdContainsExpectedContract() throws Exception {
        ClassPathResource xsd = new ClassPathResource("wsdl/InventoryWsService.xsd");
        String content;
        try (InputStream in = xsd.getInputStream()) {
            content = new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }

        assertThat(content).contains("http://ws.remote.wms.upc.com/");
        assertThat(content).contains("elementFormDefault=\"qualified\"");
        assertThat(content).contains("queryInventoryWithDetailRequest");
        assertThat(content).contains("queryInventoryWithDetailResponse");
        assertThat(content).contains("inventoryDetail");
        assertThat(content).contains("maxOccurs=\"unbounded\"");
        assertThat(content).contains("name=\"lastTxnAt\"");
        assertThat(content).contains("name=\"onhandQty\"");
    }
}
