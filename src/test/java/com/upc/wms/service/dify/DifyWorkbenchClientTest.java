package com.upc.wms.service.dify;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;

/** Contract fixtures only. These tests never contact Dify or execute a DSL/model. */
class DifyWorkbenchClientTest {
    final ObjectMapper json = new ObjectMapper();
    final AtomicInteger calls = new AtomicInteger();
    final AtomicReference<String> authorization = new AtomicReference<>();
    final AtomicReference<String> requestBody = new AtomicReference<>();
    HttpServer server;
    String baseUrl;
    volatile String body;
    volatile int status;

    @BeforeEach
    void setup() throws Exception {
        status = 200;
        body = response("有一条待入库记录 [IN-1]", "[\"IN-1\"]");
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/v1/workflows/run", exchange -> {
            calls.incrementAndGet();
            authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            requestBody.set(new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes); exchange.close();
        });
        server.start(); baseUrl = "http://127.0.0.1:" + server.getAddress().getPort() + "/v1";
    }
    @AfterEach void stop() { server.stop(0); }

    DifyWorkbenchClient client(boolean enabled) { return new DifyWorkbenchClient(json, enabled, baseUrl, "test-key"); }

    WorkbenchEvidenceService.Prepared prepared(boolean hasRows) {
        ObjectNode rows = json.createObjectNode();
        ObjectNode record = json.createObjectNode().put("inboundId", 13).put("inboundStatus", "PENDING");
        rows.putArray("inbound");
        if (hasRows) rows.withArray("inbound").add(record);
        return new WorkbenchEvidenceService.Prepared("supervisor", "查询入库", "2026-12-06T00:00:00Z", rows,
                List.of(), hasRows ? Map.of("IN-1", record) : Map.of());
    }

    String response(String answer, String ids) throws Exception {
        return json.writeValueAsString(Map.of("workflow_run_id", "fixture-run-1", "data", Map.of("status", "succeeded", "outputs",
                Map.of("answer", answer, "status", "answered", "citation_ids_json", ids))));
    }

    @Test
    void disabledClientNeverCallsUpstream() {
        assertThrows(ResponseStatusException.class, () -> client(false).run(7L, prepared(true)));
        assertEquals(0, calls.get());
    }

    @Test
    void emptyEvidenceNeverCallsUpstream() {
        var result = client(true).run(7L, prepared(false));
        assertFalse(result.executed()); assertNull(result.workflowRunId()); assertEquals(0, calls.get());
    }

    @Test
    void realHttpRequestUsesExpectedInputsAndChecksCitations() throws Exception {
        var result = client(true).run(7L, prepared(true));
        JsonNode sent = json.readTree(requestBody.get());
        assertEquals("blocking", sent.path("response_mode").asText());
        assertEquals("查询入库", sent.path("inputs").path("question").asText());
        assertTrue(sent.path("inputs").path("evidence_json").isTextual());
        assertTrue(sent.path("user").asText().matches("welllog-[a-f0-9]{64}"));
        assertEquals("Bearer test-key", authorization.get());
        assertEquals(List.of("IN-1"), result.citationIds());
        assertEquals("fixture-run-1", result.workflowRunId());
        assertTrue(result.executed()); assertEquals(1, calls.get());
    }

    @Test
    void rejectsUnknownCitation() throws Exception {
        body = response("结论 [TASK-1]", "[\"TASK-1\"]");
        assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
    }

    @Test
    void rejectsCitationMismatchAndMissingReferences() throws Exception {
        body = response("结论 [IN-1]", "[]");
        assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
        body = response("没有引用的结论", "[]");
        assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
    }

    @Test
    void upstreamFailureDoesNotLeakBodyOrRetry() {
        status = 429; body = "private-provider-message";
        var error = assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
        assertFalse(error.getMessage().contains("private-provider-message")); assertEquals(1, calls.get());
    }

    @Test
    void rejectsMalformedAndOversizedResponses() {
        body = "not-json";
        assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
        body = "x".repeat(256 * 1024 + 2);
        assertThrows(ResponseStatusException.class, () -> client(true).run(7L, prepared(true)));
    }

    @Test
    void refusesCredentialsInUrlAndRemotePlainHttp() {
        assertThrows(IllegalArgumentException.class, () -> new DifyWorkbenchClient(json, false, "http://example.com/v1", ""));
        assertThrows(IllegalArgumentException.class, () -> new DifyWorkbenchClient(json, false, "https://key@example.com/v1", ""));
    }
}
