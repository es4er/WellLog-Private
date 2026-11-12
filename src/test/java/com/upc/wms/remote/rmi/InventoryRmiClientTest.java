package com.upc.wms.remote.rmi;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.MockedStatic;

import java.math.BigDecimal;
import java.rmi.NotBoundException;
import java.rmi.RemoteException;
import java.rmi.registry.LocateRegistry;
import java.rmi.registry.Registry;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class InventoryRmiClientTest {

    private static final String HOST = "127.0.0.1";
    private static final int REGISTRY_PORT = 1099;
    private static final String SERVICE_NAME = "InventoryRmiQuery";

    private MockedStatic<LocateRegistry> locateRegistryMock;
    private Registry registryMock;
    private InventoryRmiQuery stubMock;

    @BeforeEach
    void setUp() throws Exception {
        registryMock = mock(Registry.class);
        stubMock = mock(InventoryRmiQuery.class);
        locateRegistryMock = mockStatic(LocateRegistry.class);
        locateRegistryMock.when(() -> LocateRegistry.getRegistry(HOST, REGISTRY_PORT)).thenReturn(registryMock);
        when(registryMock.lookup(SERVICE_NAME)).thenReturn(stubMock);
    }

    @AfterEach
    void tearDown() throws Exception {
        locateRegistryMock.close();
    }

    @Test
    void queryInventoryWithDetail_returnsDtoListFromRemoteStub() throws Exception {
        List<RmiInventoryDetailDTO> expected = List.of(sampleDetail());
        when(stubMock.queryInventoryWithDetail()).thenReturn(expected);

        InventoryRmiClient client = new InventoryRmiClient(HOST, REGISTRY_PORT, SERVICE_NAME);
        List<RmiInventoryDetailDTO> result = client.queryInventoryWithDetail();

        assertThat(result).isNotNull().hasSize(1);
        assertThat(result.get(0).getBatchNo()).isEqualTo("DEMO-BATCH-001");
        assertThat(result.get(0).getLocationCode()).isEqualTo("DEMO-A-01");
        assertThat(result.get(0).getAvailableQty()).isEqualByComparingTo(BigDecimal.valueOf(20));
        verify(registryMock, times(1)).lookup(SERVICE_NAME);
        verify(stubMock, times(1)).queryInventoryWithDetail();
    }

    @Test
    void queryInventoryWithDetail_obtainsInventoryRmiQueryRemoteInterface() throws Exception {
        when(stubMock.queryInventoryWithDetail()).thenReturn(List.of());

        InventoryRmiClient client = new InventoryRmiClient(HOST, REGISTRY_PORT, SERVICE_NAME);

        List<RmiInventoryDetailDTO> result = client.queryInventoryWithDetail();

        assertThat(result).isNotNull().isEmpty();
        verify(stubMock, times(1)).queryInventoryWithDetail();
    }

    @Test
    void queryInventoryWithDetail_remoteCallThrows_wrapsIntoIllegalStateException() throws Exception {
        when(stubMock.queryInventoryWithDetail()).thenThrow(new RemoteException("remote boom"));

        InventoryRmiClient client = new InventoryRmiClient(HOST, REGISTRY_PORT, SERVICE_NAME);

        assertThatThrownBy(() -> client.queryInventoryWithDetail())
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining(SERVICE_NAME);
    }

    @Test
    void queryInventoryWithDetail_registryLookupFails_throwsIllegalStateException() throws Exception {
        when(registryMock.lookup(SERVICE_NAME)).thenThrow(new NotBoundException());

        InventoryRmiClient client = new InventoryRmiClient(HOST, REGISTRY_PORT, SERVICE_NAME);

        assertThatThrownBy(() -> client.queryInventoryWithDetail())
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining(SERVICE_NAME);
    }

    private RmiInventoryDetailDTO sampleDetail() {
        RmiInventoryDetailDTO dto = new RmiInventoryDetailDTO();
        dto.setBatchNo("DEMO-BATCH-001");
        dto.setLocationCode("DEMO-A-01");
        dto.setAvailableQty(BigDecimal.valueOf(20));
        return dto;
    }
}
