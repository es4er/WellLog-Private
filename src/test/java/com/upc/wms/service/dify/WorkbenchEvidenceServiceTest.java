package com.upc.wms.service.dify;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.agent.log.AgentTaskLogService;
import com.upc.wms.dto.PmcWorkbenchOverview;
import com.upc.wms.entity.InInboundOrder;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.*;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class WorkbenchEvidenceServiceTest {
    final UserService users = mock(UserService.class);
    final PmcWorkbenchService plans = mock(PmcWorkbenchService.class);
    final InboundService inbound = mock(InboundService.class);
    final QualityService quality = mock(QualityService.class);
    final InventoryService inventory = mock(InventoryService.class);
    final OutboundService outbound = mock(OutboundService.class);
    final AgentTaskLogService tasks = mock(AgentTaskLogService.class);
    final WorkbenchEvidenceService service = new WorkbenchEvidenceService(users, plans, inbound, quality,
            inventory, outbound, tasks, new ObjectMapper().findAndRegisterModules());
    SysUser user;

    @BeforeEach
    void setup() {
        user = new SysUser(); user.setUserStatus("ENABLED"); user.setDeletedFlag(0);
        when(users.getUserById(7L)).thenReturn(user);
    }

    @Test
    void warehouseReadsOnlyInboundAndOutbound() {
        when(users.hasRole(7L, "WAREHOUSE")).thenReturn(true);
        var result = service.prepare(7L, "supervisor", "综合分析当前业务");
        assertEquals(List.of("inbound", "outbound"), result.sources().stream().map(WorkbenchEvidenceService.SourceSummary::expert).toList());
        assertFalse(result.evidence().has("task"));
        verify(inbound).listPendingInbound(); verify(outbound).listPendingOutbound();
        verifyNoInteractions(plans, quality, inventory, tasks);
    }

    @Test
    void unauthorizedExpertAndDisabledAccountNeverReadData() {
        when(users.hasRole(7L, "WAREHOUSE")).thenReturn(true);
        assertEquals(403, assertThrows(ResponseStatusException.class,
                () -> service.prepare(7L, "task", "查询任务")).getStatusCode().value());
        user.setUserStatus("DISABLED");
        assertThrows(ResponseStatusException.class, () -> service.prepare(7L, "inbound", "查询入库"));
        verifyNoInteractions(plans, inbound, quality, inventory, outbound, tasks);
    }

    @Test
    void errorIsNotEvidenceAndDoesNotExposeDatabaseDetails() {
        when(users.hasRole(7L, "WAREHOUSE")).thenReturn(true);
        when(inbound.listPendingInbound()).thenThrow(new IllegalStateException("password=do-not-expose"));
        var result = service.prepare(7L, "inbound", "查询入库");
        assertEquals("unavailable", result.sources().get(0).state());
        assertTrue(result.citations().isEmpty());
        assertFalse(result.toString().contains("do-not-expose"));
    }

    @Test
    void limitsRecordsAndUsesOnlyApprovedBusinessFields() {
        when(users.hasRole(7L, "WAREHOUSE")).thenReturn(true);
        when(inbound.listPendingInbound()).thenReturn(IntStream.range(1, 32).mapToObj(i -> {
            InInboundOrder row = new InInboundOrder(); row.setInboundId((long) i); row.setInboundNo("IN-" + i);
            row.setInboundBy(999L); return row;
        }).toList());
        var result = service.prepare(7L, "inbound", "查询入库");
        assertEquals(20, result.citations().size());
        assertEquals(31, result.sources().get(0).total());
        assertTrue(result.sources().get(0).truncated());
        assertTrue(result.evidence().path("inbound").get(0).path("collectionTruncated").asBoolean());
        assertFalse(result.evidence().toString().contains("inboundBy"));
        assertEquals(1L, result.citations().get("IN-1").path("inboundId").asLong());
    }

    @Test
    void nestedListsAreBoundedAndMarked() {
        when(users.hasRole(7L, "PMC")).thenReturn(true);
        PmcWorkbenchOverview overview = new PmcWorkbenchOverview();
        overview.setRiskSummary(IntStream.range(0, 15).mapToObj(i -> "风险" + i).toList());
        when(plans.getEvidenceOverview()).thenReturn(overview);
        var result = service.prepare(7L, "plan", "计划风险分析");
        assertEquals(8, result.evidence().path("plan").get(0).path("riskSummary").size());
        assertTrue(result.sources().get(0).truncated());
        verify(plans, never()).getOverview();
    }

    @Test
    void rejectsInvalidInputBeforeReadingData() {
        assertThrows(ResponseStatusException.class, () -> service.prepare(7L, "missing", "问题"));
        assertThrows(ResponseStatusException.class, () -> service.prepare(7L, "plan", "a"));
        assertThrows(ResponseStatusException.class, () -> service.prepare(7L, "plan", "x".repeat(2001)));
        verifyNoInteractions(users, plans, inbound, quality, inventory, outbound, tasks);
    }
}
