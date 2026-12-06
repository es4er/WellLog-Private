package com.upc.wms.service.dify;

import com.upc.wms.mapper.*;
import com.upc.wms.service.IntegrationService;
import com.upc.wms.service.KitAvailabilityService;
import com.upc.wms.service.PmcExceptionAiSuggestionService;
import com.upc.wms.service.impl.PmcWorkbenchServiceImpl;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class PmcEvidenceOverviewTest {
    @Test
    void factsOnlyPathSkipsAiSuggestionsAndIntegrationEnrichment() {
        var suggestions = mock(PmcExceptionAiSuggestionService.class);
        var integration = mock(IntegrationService.class);
        var outbound = mock(OutOrderMapper.class);
        var service = new PmcWorkbenchServiceImpl(mock(PmcProductionPlanMapper.class),
                mock(PmcProductionPlanLineMapper.class), mock(PmcRequisitionOrderMapper.class),
                mock(OrdCustomerOrderMapper.class), mock(OrdCustomerOrderLineMapper.class), mock(MdItemMapper.class),
                mock(InvSafetyStockRuleMapper.class), outbound, mock(OutPickingTaskMapper.class),
                mock(OutReviewTaskMapper.class), mock(OutReviewLineMapper.class), mock(OutReviewExceptionMapper.class),
                mock(InvAlertRecordMapper.class), mock(InvTransactionMapper.class), mock(SysUserMapper.class),
                integration, suggestions, mock(KitAvailabilityService.class));
        var overview = service.getEvidenceOverview();
        assertNotNull(overview.getPlans());
        assertNotNull(overview.getDataSources());
        assertNull(overview.getOutboundExceptions());
        verifyNoInteractions(suggestions, integration, outbound);
    }
}
