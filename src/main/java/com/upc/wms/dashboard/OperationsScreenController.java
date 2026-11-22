package com.upc.wms.dashboard;

import com.upc.wms.common.Result;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/operations-screen")
public class OperationsScreenController {
    private final OperationsScreenService service;
    private final OperationsScreenAccess access;

    public OperationsScreenController(OperationsScreenService service, OperationsScreenAccess access) {
        this.service = service;
        this.access = access;
    }

    @GetMapping("/snapshot")
    public Result<OperationsScreenSnapshot> snapshot(@RequestAttribute("userId") Long userId,
            @RequestParam(required = false) Long warehouseId, @RequestParam(defaultValue = "latest") String range,
            @RequestParam(required = false) String demoRole) {
        access.requireAccess(userId, "inventory".equals(demoRole));
        return Result.success(service.snapshot(warehouseId, range));
    }
}
