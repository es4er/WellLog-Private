package com.upc.wms.remote.ws.dto;

import jakarta.xml.bind.JAXBContext;
import jakarta.xml.bind.JAXBException;
import jakarta.xml.bind.Marshaller;
import jakarta.xml.bind.Unmarshaller;
import org.junit.jupiter.api.Test;

import java.io.StringReader;
import java.io.StringWriter;
import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class WsInventoryDetailJAXBTest {

    private final JAXBContext context;

    WsInventoryDetailJAXBTest() throws JAXBException {
        this.context = JAXBContext.newInstance(WsInventoryDetailDTO.class);
    }

    @Test
    void marshalSingleInventoryDetailToXml() throws JAXBException {
        WsInventoryDetailDTO dto = sampleDto();

        Marshaller marshaller = context.createMarshaller();
        StringWriter writer = new StringWriter();
        marshaller.marshal(dto, writer);
        String xml = writer.toString();

        assertThat(xml).contains("inventoryDetail");
        assertThat(xml).contains("DEMO-MAT-001");
        assertThat(xml).contains("DEMO-BATCH-001");
        assertThat(xml).contains("DEMO-A-01");
        assertThat(xml).contains("20");
    }

    @Test
    void unmarshalInventoryDetailFromXml() throws JAXBException {
        String xml = "<ns:inventoryDetail xmlns:ns=\"http://ws.remote.wms.upc.com/\""
                + " xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\">"
                + "<ns:inventoryId>1</ns:inventoryId>"
                + "<ns:warehouseId>1</ns:warehouseId>"
                + "<ns:locationId>1</ns:locationId>"
                + "<ns:itemId>1</ns:itemId>"
                + "<ns:batchId>1</ns:batchId>"
                + "<ns:itemCode>DEMO-MAT-001</ns:itemCode>"
                + "<ns:itemName>DEMO 物料</ns:itemName>"
                + "<ns:batchNo>DEMO-BATCH-001</ns:batchNo>"
                + "<ns:locationCode>DEMO-A-01</ns:locationCode>"
                + "<ns:onhandQty>30</ns:onhandQty>"
                + "<ns:availableQty>20</ns:availableQty>"
                + "<ns:reservedQty>0</ns:reservedQty>"
                + "<ns:frozenQty>0</ns:frozenQty>"
                + "<ns:inventoryStatus>AVAILABLE</ns:inventoryStatus>"
                + "<ns:lastTxnAt>2026-11-08T10:15:30</ns:lastTxnAt>"
                + "</ns:inventoryDetail>";

        Unmarshaller unmarshaller = context.createUnmarshaller();
        WsInventoryDetailDTO dto = (WsInventoryDetailDTO) unmarshaller.unmarshal(new StringReader(xml));

        assertThat(dto).isNotNull();
        assertThat(dto.getItemCode()).isEqualTo("DEMO-MAT-001");
        assertThat(dto.getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(dto.getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(dto.getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
        assertThat(dto.getLastTxnAt()).isEqualTo(LocalDateTime.of(2026, 11, 8, 10, 15, 30));
    }

    @Test
    void marshalQueryInventoryWithDetailResponseWithRepeatedInventoryDetail() throws JAXBException {
        QueryInventoryWithDetailResponse response = new QueryInventoryWithDetailResponse(List.of(sampleDto()));

        JAXBContext responseContext = JAXBContext.newInstance(QueryInventoryWithDetailResponse.class);
        Marshaller marshaller = responseContext.createMarshaller();
        StringWriter writer = new StringWriter();
        marshaller.marshal(response, writer);
        String xml = writer.toString();

        assertThat(xml).contains("queryInventoryWithDetailResponse");
        assertThat(xml).contains("inventoryDetail");
        assertThat(xml).contains("DEMO-MAT-001");
    }

    private WsInventoryDetailDTO sampleDto() {
        WsInventoryDetailDTO dto = new WsInventoryDetailDTO();
        dto.setInventoryId(1L);
        dto.setWarehouseId(1L);
        dto.setLocationId(1L);
        dto.setItemId(1L);
        dto.setBatchId(1L);
        dto.setItemCode("DEMO-MAT-001");
        dto.setItemName("DEMO 物料");
        dto.setBatchNo("DEMO-BATCH-001");
        dto.setLocationCode("DEMO-A-01");
        dto.setOnhandQty(BigDecimal.valueOf(30));
        dto.setAvailableQty(BigDecimal.valueOf(20));
        dto.setReservedQty(BigDecimal.ZERO);
        dto.setFrozenQty(BigDecimal.ZERO);
        dto.setInventoryStatus("AVAILABLE");
        dto.setLastTxnAt(LocalDateTime.of(2026, 11, 8, 10, 15, 30));
        return dto;
    }
}
