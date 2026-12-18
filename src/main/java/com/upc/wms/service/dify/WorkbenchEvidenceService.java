package com.upc.wms.service.dify;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.upc.wms.agent.log.AgentTaskLogService;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.*;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

import java.time.Instant;
import java.util.*;

/** Read-only evidence collection. Client role / evidence JSON is never trusted. */
@Service
@RequiredArgsConstructor
public class WorkbenchEvidenceService {
    public static final List<String> EXPERTS = List.of("plan", "inbound", "quality", "inventory", "outbound", "task");
    private static final Map<String, String> ROLES = Map.of("plan", "PMC", "inbound", "WAREHOUSE",
            "quality", "QUALITY", "inventory", "INVENTORY", "outbound", "WAREHOUSE", "task", "ADMIN");
    private static final Map<String, String> PREFIXES = Map.of("plan", "PLAN", "inbound", "IN",
            "quality", "QUA", "inventory", "INV", "outbound", "OUT", "task", "TASK");
    private static final Map<String, String> SOURCES = Map.of("plan", "/pmc/workbench/overview",
            "inbound", "/inbound/pending", "quality", "/quality/workbench", "inventory", "/inventory/alerts",
            "outbound", "/outbound/pending", "task", "/agent/task/list");
    private static final Map<String, List<String>> FIELDS = Map.of(
            "plan", List.of("plans", "shortages", "pendingReview", "riskSummary", "dataSources"),
            "quality", List.of("tasks", "pendingInspection", "inspectingCount", "todayCompleted", "passRatePercent", "openIssues"),
            "inbound", List.of("inboundId", "inboundNo", "receiptId", "inboundType", "warehouseId", "inboundStatus"),
            "outbound", List.of("outboundId", "outboundNo", "requisitionId", "outboundType", "warehouseId", "outboundStatus"),
            "inventory", List.of("alertId", "ruleId", "warehouseId", "itemId", "alertType", "alertQty", "alertStatus", "createdAt"),
            "task", List.of("id", "taskNo", "taskType", "businessNo", "status", "currentAgent", "startTime", "endTime"));
    private final UserService users;
    private final PmcWorkbenchService plans;
    private final InboundService inbound;
    private final QualityService quality;
    private final InventoryService inventory;
    private final OutboundService outbound;
    private final AgentTaskLogService tasks;
    private final ObjectMapper json;

    public List<String> allowedExperts(Long userId) {
        SysUser user = userId == null ? null : users.getUserById(userId);
        if (user == null || !"ENABLED".equals(user.getUserStatus()) || Objects.equals(user.getDeletedFlag(), 1)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "当前账号不可访问工作台证据。");
        }
        if (users.hasRole(userId, "ADMIN")) return EXPERTS;
        return EXPERTS.stream().filter(expert -> users.hasRole(userId, ROLES.get(expert))).toList();
    }

    public Prepared prepare(Long userId, String workflow, String question) {
        if (!("supervisor".equals(workflow) || EXPERTS.contains(workflow))) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "未知工作流。");
        }
        if (question == null || question.trim().length() < 2 || question.length() > 2000) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请输入 2–2000 字的问题。");
        }
        List<String> allowed = allowedExperts(userId);
        if (allowed.isEmpty() || (!"supervisor".equals(workflow) && !allowed.contains(workflow))) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "当前岗位没有该工作流的数据访问权限。");
        }
        List<String> selected = "supervisor".equals(workflow) ? allowed : List.of(workflow);
        ObjectNode evidence = json.createObjectNode();
        List<SourceSummary> summaries = new ArrayList<>();
        Map<String, JsonNode> citations = new LinkedHashMap<>();
        for (String expert : selected) {
            ArrayNode rows = json.createArrayNode();
            String state = "ready";
            boolean truncated = false;
            int total = 0;
            try {
                JsonNode raw = json.valueToTree(read(expert));
                List<JsonNode> records = new ArrayList<>();
                if (raw.isArray()) raw.forEach(records::add);
                else if (raw.isObject() && !raw.isEmpty()) records.add(raw);
                total = records.size();
                // Keep each expert below 8 KB so six branches fit the DSL's 60 KB input.
                for (JsonNode record : records) {
                    ObjectNode projected = json.createObjectNode();
                    for (String field : FIELDS.get(expert)) {
                        if (record.hasNonNull(field)) projected.set(field, record.get(field));
                    }
                    if (projected.isEmpty()) continue;
                    boolean[] limited = {false};
                    JsonNode safe = limit(projected, limited, 0);
                    truncated |= limited[0];
                    if (rows.size() == 20 || rows.toString().length() + safe.toString().length() > 7000) {
                        truncated = true;
                        break;
                    }
                    rows.add(safe);
                }
                if (rows.isEmpty()) state = total == 0 ? "empty" : "too_large";
                // These are data fields, so the LLM sees the same limits as the preview user.
                if (!rows.isEmpty()) {
                    ObjectNode first = (ObjectNode) rows.get(0);
                    first.put("evidenceScope", "按当前岗位读取；仅返回选定字段，列表最多20条，嵌套列表最多8条。");
                    first.put("sourceRecordCount", total);
                    first.put("collectionTruncated", truncated);
                }
                for (int i = 0; i < rows.size(); i++) {
                    citations.put(PREFIXES.get(expert) + "-" + (i + 1), rows.get(i));
                }
            } catch (RuntimeException ex) {
                // Never include exception text (SQL, credentials, infrastructure details) as evidence.
                state = "unavailable";
                rows.removeAll();
            }
            evidence.set(expert, rows);
            summaries.add(new SourceSummary(expert, SOURCES.get(expert), state, total, rows.size(), truncated));
        }
        return new Prepared(workflow, question.trim(), Instant.now().toString(), evidence, summaries, citations);
    }

    private Object read(String expert) {
        return switch (expert) {
            case "plan" -> plans.getEvidenceOverview();
            case "inbound" -> inbound.listPendingInbound();
            case "quality" -> quality.getWorkbench();
            case "inventory" -> inventory.listInventoryAlerts();
            case "outbound" -> outbound.listPendingOutbound();
            case "task" -> tasks.listTasks();
            default -> throw new IllegalArgumentException("Unknown expert");
        };
    }

    private JsonNode limit(JsonNode node, boolean[] truncated, int depth) {
        if (depth > 6) { truncated[0] = true; return json.getNodeFactory().textNode("内容已截断"); }
        if (node.isObject()) {
            ObjectNode result = json.createObjectNode();
            node.fields().forEachRemaining(entry -> {
                String key = entry.getKey().toLowerCase(Locale.ROOT);
                if (!key.matches(".*(password|secret|token|phone|email|face|embedding).*")) {
                    result.set(entry.getKey(), limit(entry.getValue(), truncated, depth + 1));
                }
            });
            return result;
        }
        if (node.isArray()) {
            ArrayNode result = json.createArrayNode();
            for (int i = 0; i < Math.min(8, node.size()); i++) result.add(limit(node.get(i), truncated, depth + 1));
            truncated[0] |= node.size() > 8;
            return result;
        }
        if (node.isTextual() && node.textValue().length() > 240) {
            truncated[0] = true;
            return json.getNodeFactory().textNode(node.textValue().substring(0, 240) + "…");
        }
        return node;
    }

    public record SourceSummary(String expert, String source, String state, int total, int included, boolean truncated) {}
    public record Prepared(String workflow, String question, String collectedAt, ObjectNode evidence,
                           List<SourceSummary> sources, Map<String, JsonNode> citations) {}
}
