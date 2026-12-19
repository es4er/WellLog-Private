package com.upc.wms.service;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.IntIntegrationMessage;
import com.upc.wms.entity.IntSystem;
import com.upc.wms.mapper.IntIntegrationMessageMapper;
import com.upc.wms.mapper.IntSystemMapper;
import com.upc.wms.mapper.MdItemMapper;
import com.upc.wms.mapper.OrdCustomerOrderMapper;
import com.upc.wms.service.impl.IntegrationServiceImpl;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;

import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class IntegrationMessageServiceTest {
    private final IntSystemMapper systems = mock(IntSystemMapper.class);
    private final IntIntegrationMessageMapper messages = mock(IntIntegrationMessageMapper.class);
    private final OrdCustomerOrderMapper orders = mock(OrdCustomerOrderMapper.class);
    private final MdItemMapper items = mock(MdItemMapper.class);
    private final OrderService orderService = mock(OrderService.class);
    private final IntegrationServiceImpl service = new IntegrationServiceImpl(
            systems, messages, orders, items, orderService);

    @ParameterizedTest
    @ValueSource(strings = {"IN", "OUT"})
    void registeredSystemCanSavePendingMessage(String direction) {
        IntSystem system = new IntSystem();
        system.setSystemId(7L);
        when(systems.selectById(7L)).thenReturn(system);
        when(messages.insert(any(IntIntegrationMessage.class))).thenAnswer(invocation -> {
            IntIntegrationMessage message = invocation.getArgument(0);
            message.setMessageId(42L);
            return 1;
        });

        IntIntegrationMessage saved = save(direction, 7L);

        ArgumentCaptor<IntIntegrationMessage> inserted = ArgumentCaptor.forClass(IntIntegrationMessage.class);
        verify(messages).insert(inserted.capture());
        verify(systems).selectById(7L);
        assertSame(saved, inserted.getValue());
        assertEquals(42L, saved.getMessageId());
        assertEquals(7L, saved.getSystemId());
        assertEquals(direction, saved.getDirection());
        assertEquals("PENDING", saved.getProcessStatus());
        assertEquals(0, saved.getRetryCount());
        assertEquals("CUSTOMER_ORDER", saved.getMessageType());
        assertEquals("ORDER-1", saved.getBusinessKey());
        assertEquals("{}", saved.getPayloadJson());
        assertNotNull(saved.getCreatedAt());
        verifyNoInteractions(orders, items, orderService);
    }

    @ParameterizedTest
    @ValueSource(strings = {"IN", "OUT"})
    void unknownSystemIsRejectedBeforeMessageInsert(String direction) {
        BusinessException error = assertThrows(BusinessException.class, () -> save(direction, 99L));

        assertTrue(error.getMessage().contains("systemId=99"));
        assertTrue(error.getMessage().contains("维护系统集成"));
        verify(systems).selectById(99L);
        verifyNoInteractions(messages, orders, items, orderService);
    }

    @ParameterizedTest
    @MethodSource("invalidIdsAndDirections")
    void invalidSystemIdIsRejectedBeforeAnyMapperCall(String direction, Long systemId) {
        BusinessException error = assertThrows(BusinessException.class, () -> save(direction, systemId));

        assertTrue(error.getMessage().contains("systemId=" + systemId));
        assertTrue(error.getMessage().contains("维护系统集成"));
        verifyNoInteractions(systems, messages, orders, items, orderService);
    }

    private IntIntegrationMessage save(String direction, Long systemId) {
        return "IN".equals(direction)
                ? service.saveInboundMessage(systemId, "CUSTOMER_ORDER", "ORDER-1", "{}")
                : service.saveOutboundMessage(systemId, "CUSTOMER_ORDER", "ORDER-1", "{}");
    }

    private static Stream<Arguments> invalidIdsAndDirections() {
        return Stream.of("IN", "OUT").flatMap(direction ->
                Stream.of((Long) null, 0L, -1L).map(id -> Arguments.of(direction, id)));
    }
}
