package com.upc.wms.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.service.dify.DifyWorkbenchClient;
import com.upc.wms.service.dify.WorkbenchEvidenceService;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;

import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class DifyWorkbenchControllerTest {
    final WorkbenchEvidenceService evidence = mock(WorkbenchEvidenceService.class);
    final DifyWorkbenchClient client = new DifyWorkbenchClient(new ObjectMapper(), false, "https://api.dify.ai/v1", "");

    @Test
    void forgedRoleCannotChangeSettingsAndNoCredentialsAreReturned() throws Exception {
        when(evidence.allowedExperts(7L)).thenReturn(List.of("inbound", "outbound"));
        MockMvcBuilders.standaloneSetup(new DifyWorkbenchController(evidence, client)).build()
                .perform(get("/agent/dify/settings").requestAttr("userId", 7L).header("X-Role", "ADMIN"))
                .andExpect(status().isOk()).andExpect(header().string("Cache-Control", "no-store"))
                .andExpect(jsonPath("$.data.available").value(false))
                .andExpect(jsonPath("$.data.allowedExperts[0]").value("inbound"))
                .andExpect(jsonPath("$.data.apiKey").doesNotExist());
        verify(evidence).allowedExperts(7L);
    }

    @Test
    void disabledRunDoesNotEvenCollectBusinessData() throws Exception {
        MockMvcBuilders.standaloneSetup(new DifyWorkbenchController(evidence, client)).build()
                .perform(post("/agent/dify/run").requestAttr("userId", 7L).contentType("application/json")
                        .content("{\"question\":\"综合分析\",\"role\":\"ADMIN\",\"evidence_json\":\"forged\"}"))
                .andExpect(status().isConflict()).andExpect(jsonPath("$.code").value(409));
        verifyNoInteractions(evidence);
    }
}
