package com.upc.wms.remote.ws.client;

import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import org.junit.jupiter.api.Test;
import org.springframework.ws.client.WebServiceClientException;
import org.springframework.ws.client.WebServiceIOException;
import org.springframework.ws.client.core.WebServiceTemplate;
import org.springframework.ws.soap.SoapMessage;
import org.springframework.ws.soap.client.SoapFaultClientException;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class InventoryWsClientImplTest {

    private static final String CLIENT_URI = "http://localhost:8088/inventory/ws";

    private final WebServiceTemplate webServiceTemplate = mock(WebServiceTemplate.class);
    private final InventoryWsClientImpl inventoryWsClient = new InventoryWsClientImpl(webServiceTemplate);

    @Test
    void queryInventoryWithDetail_returnsInventoryDetailList() {
        QueryInventoryWithDetailResponse response = new QueryInventoryWithDetailResponse(List.of(sampleDto()));
        when(webServiceTemplate.getDefaultUri()).thenReturn(CLIENT_URI);
        when(webServiceTemplate.marshalSendAndReceive(eq(CLIENT_URI), any(QueryInventoryWithDetailRequest.class))).thenReturn(response);

        List<WsInventoryDetailDTO> result = inventoryWsClient.queryInventoryWithDetail();

        assertThat(result).hasSize(1);
        assertThat(result.get(0).getItemCode()).isEqualTo("DEMO-MAT-001");
        assertThat(result.get(0).getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(result.get(0).getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(result.get(0).getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
        assertThat(result.get(0).getLastTxnAt()).isEqualTo(LocalDateTime.of(2026, 11, 8, 10, 15, 30));
    }

    @Test
    void queryInventoryWithDetail_emptyListReturnsEmptyList() {
        QueryInventoryWithDetailResponse response = new QueryInventoryWithDetailResponse(new ArrayList<>());
        when(webServiceTemplate.getDefaultUri()).thenReturn(CLIENT_URI);
        when(webServiceTemplate.marshalSendAndReceive(eq(CLIENT_URI), any(QueryInventoryWithDetailRequest.class))).thenReturn(response);

        List<WsInventoryDetailDTO> result = inventoryWsClient.queryInventoryWithDetail();

        assertThat(result).isNotNull().isEmpty();
    }

    @Test
    void queryInventoryWithDetail_propagatesSoapFault() {
        SoapFaultClientException soapFaultClientException = new SoapFaultClientException(mock(SoapMessage.class));
        when(webServiceTemplate.getDefaultUri()).thenReturn(CLIENT_URI);
        when(webServiceTemplate.marshalSendAndReceive(anyString(), any(QueryInventoryWithDetailRequest.class))).thenThrow(soapFaultClientException);

        assertThatThrownBy(() -> inventoryWsClient.queryInventoryWithDetail())
                .isInstanceOf(SoapFaultClientException.class);
    }

    @Test
    void queryInventoryWithDetail_propagatesTransportException() {
        when(webServiceTemplate.getDefaultUri()).thenReturn(CLIENT_URI);
        when(webServiceTemplate.marshalSendAndReceive(anyString(), any(QueryInventoryWithDetailRequest.class)))
                .thenThrow(new WebServiceIOException("connect failed"));

        assertThatThrownBy(() -> inventoryWsClient.queryInventoryWithDetail())
                .isInstanceOf(WebServiceIOException.class);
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
