package com.upc.wms.controller;

import com.upc.wms.common.Result;
import com.upc.wms.service.dify.DifyWorkbenchClient;
import com.upc.wms.service.dify.WorkbenchEvidenceService;
import lombok.RequiredArgsConstructor;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/agent/dify")
@RequiredArgsConstructor
public class DifyWorkbenchController {
    private final WorkbenchEvidenceService evidence;
    private final DifyWorkbenchClient client;

    @GetMapping("/settings")
    public ResponseEntity<Result<Map<String, Object>>> settings(@RequestAttribute("userId") Long userId) {
        List<String> allowed = evidence.allowedExperts(userId);
        return ok(Map.of("enabled", client.enabled(), "configured", client.configured(), "available", client.available(),
                "allowedExperts", allowed, "executionWorkflow", "supervisor"));
    }

    @PostMapping("/prepare")
    public ResponseEntity<Result<WorkbenchEvidenceService.Prepared>> prepare(@RequestAttribute("userId") Long userId,
            @RequestBody PrepareRequest request) {
        return ok(evidence.prepare(userId, request.workflow(), request.question()));
    }

    @PostMapping("/run")
    public ResponseEntity<Result<DifyWorkbenchClient.RunResult>> run(@RequestAttribute("userId") Long userId,
            @RequestBody PrepareRequest request) {
        client.requireAvailable();
        // Fresh server-side data and permissions on every run; never accept browser-provided evidence.
        return ok(client.run(userId, evidence.prepare(userId, "supervisor", request.question())));
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<Result<Object>> handle(ResponseStatusException error) {
        return ResponseEntity.status(error.getStatusCode()).cacheControl(CacheControl.noStore())
                .body(Result.error(error.getStatusCode().value(), error.getReason()));
    }

    private static <T> ResponseEntity<Result<T>> ok(T body) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Result.success(body));
    }

    public record PrepareRequest(String workflow, String question) {}
}
