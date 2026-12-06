package com.upc.wms.service.dify;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.server.ResponseStatusException;

import java.net.URI;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.*;
import java.util.regex.Pattern;

/** Opt-in client for the supervisor app; isolated from knowledge-service DIFY_API_KEY. */
@Service
public class DifyWorkbenchClient {
    private static final Pattern CITATION = Pattern.compile("\\[([A-Z]+-[0-9]+)]");
    private static final Set<String> STATUSES = Set.of("answered", "insufficient_evidence", "needs_clarification", "invalid_evidence", "upstream_error");
    private final boolean enabled;
    private final String apiKey;
    private final RestClient client;
    private final ObjectMapper json;

    public DifyWorkbenchClient(ObjectMapper json,
            @Value("${WMS_DIFY_WORKBENCH_ENABLED:false}") boolean enabled,
            @Value("${WMS_DIFY_WORKBENCH_BASE_URL:https://api.dify.ai/v1}") String baseUrl,
            @Value("${WMS_DIFY_WORKBENCH_API_KEY:}") String apiKey) {
        this.json = json;
        this.enabled = enabled;
        this.apiKey = apiKey.trim();
        URI uri = URI.create(baseUrl);
        boolean local = Set.of("localhost", "127.0.0.1", "::1", "[::1]").contains(Objects.toString(uri.getHost(), ""));
        if (uri.getHost() == null || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null
                || !("https".equals(uri.getScheme()) || (local && "http".equals(uri.getScheme())))) {
            throw new IllegalArgumentException("Dify 工作台地址须为 HTTPS，或本机 HTTP 地址，且不能包含凭据或查询参数。");
        }
        HttpClient transport = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(transport);
        factory.setReadTimeout(Duration.ofSeconds(100));
        client = RestClient.builder().baseUrl(baseUrl.replaceFirst("/+$", "")).requestFactory(factory).build();
    }

    public boolean enabled() { return enabled; }
    public boolean configured() { return !apiKey.isEmpty(); }
    public boolean available() { return enabled && configured(); }

    public void requireAvailable() {
        if (!available()) throw new ResponseStatusException(HttpStatus.CONFLICT, "当前为草稿模式，尚未启用已发布的 Dify 工作台应用。");
    }

    public RunResult run(Long userId, WorkbenchEvidenceService.Prepared prepared) {
        requireAvailable();
        if (!"supervisor".equals(prepared.workflow())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "实际分析统一使用总协调工作流；独立专家用于编排查看和证据预览。");
        }
        if (prepared.citations().isEmpty()) {
            return new RunResult(false, null, "insufficient_evidence", "当前没有可用的岗位证据，未调用模型。", List.of(), 0, prepared);
        }
        Map<String, Object> payload = Map.of("inputs", Map.of("question", prepared.question(), "evidence_json", prepared.evidence().toString()),
                "response_mode", "blocking", "user", anonymousUser(userId));
        long started = System.nanoTime();
        JsonNode response;
        try {
            response = client.post().uri("/workflows/run").header("Authorization", "Bearer " + apiKey)
                    .contentType(MediaType.APPLICATION_JSON).body(payload).exchange((request, upstream) -> {
                        if (!upstream.getStatusCode().is2xxSuccessful()) {
                            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "Dify 调用未成功，请在 Dify 日志中检查发布状态、额度和模型配置。");
                        }
                        byte[] bytes = upstream.getBody().readNBytes(256 * 1024 + 1);
                        if (bytes.length > 256 * 1024) throw invalidOutput();
                        try { return json.readTree(bytes); }
                        catch (Exception ex) { throw invalidOutput(); }
                    });
        } catch (RestClientException ex) {
            // No automatic retry: a timed-out request may still be running and billed upstream.
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "Dify 连接失败或等待超时。请求可能仍在上游执行，请先查看 Dify 日志，再决定是否重试。");
        }
        JsonNode data = response == null ? json.createObjectNode() : response.path("data");
        if (!"succeeded".equals(data.path("status").asText())) throw invalidOutput();
        JsonNode output = data.path("outputs");
        String answer = output.path("answer").asText("");
        String status = output.path("status").asText("");
        String runId = response.path("workflow_run_id").asText("");
        if (runId.isBlank() || runId.length() > 200 || answer.isBlank() || answer.length() > 16000 || !STATUSES.contains(status)) throw invalidOutput();
        Set<String> cited = new LinkedHashSet<>();
        CITATION.matcher(answer).results().forEach(match -> cited.add(match.group(1)));
        Set<String> declared = new LinkedHashSet<>();
        try {
            JsonNode ids = json.readTree(output.path("citation_ids_json").asText(""));
            if (!ids.isArray()) throw invalidOutput();
            for (JsonNode id : ids) {
                if (!id.isTextual()) throw invalidOutput();
                declared.add(id.textValue());
            }
        } catch (Exception ex) { throw invalidOutput(); }
        if (!cited.equals(declared) || !prepared.citations().keySet().containsAll(cited)
                || ("answered".equals(status) && cited.isEmpty())
                || (!"answered".equals(status) && !cited.isEmpty())) throw invalidOutput();
        return new RunResult(true, runId, status, answer, List.copyOf(cited),
                (System.nanoTime() - started) / 1_000_000, prepared);
    }

    private String anonymousUser(Long id) {
        try {
            // Key-scoped identifier: no direct user ID or personal information goes to Dify.
            byte[] hash = MessageDigest.getInstance("SHA-256").digest((apiKey + ":" + id).getBytes(StandardCharsets.UTF_8));
            return "welllog-" + HexFormat.of().formatHex(hash);
        } catch (Exception ex) { throw new IllegalStateException(ex); }
    }

    private static ResponseStatusException invalidOutput() {
        return new ResponseStatusException(HttpStatus.BAD_GATEWAY, "Dify 未返回符合契约的结果，或引用无法对应本次证据；未展示该回答。");
    }

    public record RunResult(boolean executed, String workflowRunId, String status, String answer,
                            List<String> citationIds, long elapsedMs, WorkbenchEvidenceService.Prepared evidence) {}
}
