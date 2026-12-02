package com.upc.wms.perf;

import com.upc.wms.common.Result;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.Map;

/*
 * 实例标识端点（负载均衡验证用，不读写任何业务数据）。
 *
 * <p>浏览器反复刷新 /perf/instance，instance 字段在 A / B 之间切换即为轮询生效，
 * 恒定不变即为 ip_hash 生效。该路径已在 JwtAuthenticationFilter 白名单放行，无需登录。
 */
@RestController
@RequestMapping("/perf")
public class InstanceController {

    /** 实例名：A=8088、B=8089，由环境变量 WMS_PERF_INSTANCE_NAME 注入 */
    @Value("${wms.perf.instance-name:A}")
    private String instanceName;

    @Value("${server.port:8088}")
    private int port;

    @GetMapping("/instance")
    public Result<Map<String, Object>> instance() {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("instance", instanceName);
        body.put("port", port);
        body.put("pid", ProcessHandle.current().pid());
        body.put("time", LocalDateTime.now().toString());
        return Result.success(body);
    }
}
