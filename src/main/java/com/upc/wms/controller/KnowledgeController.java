package com.upc.wms.controller;

import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.http.client.MultipartBodyBuilder;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.net.http.HttpClient;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;

@RestController
@RequestMapping("/api/knowledge")
public class KnowledgeController {
    private static final int MAX_FILE_BYTES = 10 * 1024 * 1024;
    private static final int MAX_CHAT_BYTES = 80 * 1024;
    private static final int MAX_JSON_RESPONSE_BYTES = 1024 * 1024;
    private static final Set<String> LIBRARIES = Set.of("personal", "system", "role", "all");
    private static final List<String> ROLE_CODES = List.of("ADMIN", "PMC", "WAREHOUSE", "QUALITY", "INVENTORY", "WORKER");

    private final UserService users;
    private final RestClient service;
    private final String serviceKey;
    private final String serviceUrl;

    public KnowledgeController(
            UserService users,
            @Value("${KNOWLEDGE_SERVICE_URL:http://127.0.0.1:8092}") String serviceUrl,
            @Value("${KNOWLEDGE_SERVICE_KEY:}") String serviceKey) {
        this.users = users;
        this.serviceKey = serviceKey;
        this.serviceUrl = serviceUrl.replaceFirst("/+$", "");
        HttpClient transport = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(4))
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(transport);
        factory.setReadTimeout(Duration.ofSeconds(240));
        this.service = RestClient.builder().baseUrl(serviceUrl).requestFactory(factory).build();
    }

    @GetMapping("/settings")
    public ResponseEntity<byte[]> settings(@RequestAttribute("userId") Long userId) {
        return forward(userId, HttpMethod.GET, "/settings", null, null, false);
    }

    @GetMapping("/documents")
    public ResponseEntity<byte[]> documents(@RequestAttribute("userId") Long userId,
            @RequestParam(defaultValue = "all") String library,
            @RequestParam(required = false) String roleCode) {
        String roleQuery = roleCode == null || roleCode.isBlank() ? "" : "&roleCode=" + validateRoleCode(roleCode);
        return forward(userId, HttpMethod.GET, "/documents?library=" + validateLibrary(library) + roleQuery, null, null, false);
    }

    @GetMapping("/graph")
    public ResponseEntity<byte[]> graph(@RequestAttribute("userId") Long userId,
            @RequestParam(defaultValue = "all") String library,
            @RequestParam(required = false) String roleCode,
            @RequestParam(defaultValue = "") String q,
            @RequestParam(required = false) String documentId,
            @RequestParam(defaultValue = "160") int limit) {
        if (q.length() > 100 || limit < 20 || limit > 300) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "图谱搜索条件或展示数量无效。");
        }
        StringBuilder path = new StringBuilder("/graph?library=").append(validateLibrary(library))
                .append("&limit=").append(limit).append("&q=").append(URLEncoder.encode(q, StandardCharsets.UTF_8));
        if (roleCode != null && !roleCode.isBlank()) path.append("&roleCode=").append(validateRoleCode(roleCode));
        if (documentId != null && !documentId.isBlank()) {
            documentPath(documentId);
            path.append("&documentId=").append(documentId);
        }
        return forward(userId, HttpMethod.GET, path.toString(), null, null, false);
    }

    @PostMapping(path = "/documents", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<byte[]> upload(@RequestAttribute("userId") Long userId,
            @RequestParam("file") MultipartFile file,
            @RequestParam(defaultValue = "personal") String library,
            @RequestParam(required = false) String roleCode,
            @RequestParam(defaultValue = "rag_graph") String buildStrategy) {
        if ("all".equals(validateLibrary(library))) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择具体的上传资料库。");
        }
        MultipartBodyBuilder body = filePart(file);
        body.part("library", library);
        body.part("buildStrategy", validateBuildStrategy(buildStrategy));
        if ("role".equals(library)) {
            body.part("roleCode", validateRoleCode(roleCode));
        }
        return forward(userId, HttpMethod.POST, "/documents", MediaType.MULTIPART_FORM_DATA, body.build(), false);
    }

    @PutMapping(path = "/documents/{documentId}", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<byte[]> replace(@RequestAttribute("userId") Long userId,
            @PathVariable String documentId,
            @RequestParam("file") MultipartFile file,
            @RequestParam(defaultValue = "rag_graph") String buildStrategy) {
        MultipartBodyBuilder body = filePart(file);
        body.part("buildStrategy", validateBuildStrategy(buildStrategy));
        return forward(userId, HttpMethod.PUT, documentPath(documentId), MediaType.MULTIPART_FORM_DATA,
                body.build(), false);
    }

    @GetMapping("/documents/{documentId}/download")
    public ResponseEntity<byte[]> download(@RequestAttribute("userId") Long userId,
            @PathVariable String documentId, @RequestParam(required = false) Integer version) {
        String path = documentPath(documentId) + "/download";
        if (version != null) {
            path += "?version=" + version;
        }
        return forward(userId, HttpMethod.GET, path, null, null, true);
    }

    @DeleteMapping("/documents/{documentId}")
    public ResponseEntity<byte[]> delete(@RequestAttribute("userId") Long userId, @PathVariable String documentId) {
        return forward(userId, HttpMethod.DELETE, documentPath(documentId), null, null, false);
    }

    @PostMapping("/documents/{documentId}/retry")
    public ResponseEntity<byte[]> retry(@RequestAttribute("userId") Long userId, @PathVariable String documentId) {
        return forward(userId, HttpMethod.POST, documentPath(documentId) + "/retry", null, null, false);
    }

    @PostMapping("/documents/{documentId}/retry-graph")
    public ResponseEntity<byte[]> retryGraph(@RequestAttribute("userId") Long userId, @PathVariable String documentId) {
        return forward(userId, HttpMethod.POST, documentPath(documentId) + "/retry-graph", null, null, false);
    }

    @PostMapping(path = "/chat", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<byte[]> chat(@RequestAttribute("userId") Long userId, HttpServletRequest request)
            throws IOException {
        byte[] body = request.getInputStream().readNBytes(MAX_CHAT_BYTES + 1);
        if (body.length > MAX_CHAT_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "问题或会话历史过长。");
        }
        return forward(userId, HttpMethod.POST, "/chat", MediaType.APPLICATION_JSON, body, false);
    }

    private ResponseEntity<byte[]> forward(Long userId, HttpMethod method, String path,
            MediaType contentType, Object body, boolean download) {
        SysUser user = users.getUserById(userId);
        if (user == null || !"ENABLED".equals(user.getUserStatus()) || Integer.valueOf(1).equals(user.getDeletedFlag())) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "当前账号无法访问资料库。");
        }
        if (serviceKey.length() < 32) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "资料服务尚未配置。");
        }
        // The caller can select a library. Only the authenticated WMS identity determines access.
        List<String> actualRoles = ROLE_CODES.stream().filter(role -> users.hasRole(userId, role)).toList();
        String systemAccess = actualRoles.contains("ADMIN") ? "write" : "read";
        RestClient.RequestBodySpec upstream = service.method(method).uri(URI.create(serviceUrl + path))
                .header("X-Knowledge-Key", serviceKey)
                .header("X-Knowledge-User", ownerKey(user))
                .header("X-Knowledge-Roles", String.join(",", actualRoles))
                .header("X-Knowledge-System-Access", systemAccess);
        if (body != null) {
            upstream.contentType(contentType).body(body);
        }
        try {
            return upstream.exchange((request, response) -> {
                if (response.getStatusCode().value() == 401 || response.getStatusCode().is3xxRedirection()) {
                    throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "资料服务连接配置无效。");
                }
                boolean fileResponse = download && response.getStatusCode().is2xxSuccessful();
                int limit = fileResponse ? MAX_FILE_BYTES : MAX_JSON_RESPONSE_BYTES;
                byte[] contents = response.getBody().readNBytes(limit + 1);
                if (contents.length > limit) {
                    throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "资料服务返回内容超过大小限制。");
                }
                ResponseEntity.BodyBuilder output = ResponseEntity.status(response.getStatusCode())
                        .cacheControl(CacheControl.noStore())
                        .header("X-Content-Type-Options", "nosniff");
                if (fileResponse) {
                    MediaType upstreamType = response.getHeaders().getContentType();
                    output.contentType(upstreamType == null ? MediaType.APPLICATION_OCTET_STREAM : upstreamType);
                    String disposition = response.getHeaders().getFirst(HttpHeaders.CONTENT_DISPOSITION);
                    if (disposition != null) {
                        output.header(HttpHeaders.CONTENT_DISPOSITION, disposition);
                    }
                } else if (contents.length > 0) {
                    MediaType upstreamType = response.getHeaders().getContentType();
                    if (upstreamType == null || !MediaType.APPLICATION_JSON.isCompatibleWith(upstreamType)) {
                        throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "资料服务返回了无效的响应。");
                    }
                    output.contentType(MediaType.APPLICATION_JSON);
                }
                return output.body(contents.length == 0 ? null : contents);
            });
        } catch (RestClientException ex) {
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "资料服务暂时无法连接，请稍后重试。");
        }
    }

    private MultipartBodyBuilder filePart(MultipartFile file) {
        if (file.getSize() > MAX_FILE_BYTES) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE, "文件大小不能超过 10 MB。");
        }
        String name = file.getOriginalFilename();
        if (file.isEmpty() || name == null || name.isBlank() || name.length() > 250
                || name.codePoints().anyMatch(Character::isISOControl)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择有效的非空文件。");
        }
        MultipartBodyBuilder body = new MultipartBodyBuilder();
        body.part("file", file.getResource(), MediaType.APPLICATION_OCTET_STREAM).filename(name);
        return body;
    }

    private String documentPath(String id) {
        if (!id.matches("[0-9a-f]{32}")) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "资料不存在。");
        }
        return "/documents/" + id;
    }

    private String validateLibrary(String name) {
        if (!LIBRARIES.contains(name)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "资料库范围无效。");
        }
        return name;
    }

    private String validateBuildStrategy(String strategy) {
        if ("rag".equals(strategy) || "rag_graph".equals(strategy)) {
            return strategy;
        }
        return "rag_graph";
    }

    private String validateRoleCode(String roleCode) {
        if (roleCode == null || !ROLE_CODES.contains(roleCode)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "请选择有效的资料所属岗位。");
        }
        return roleCode;
    }

    private String ownerKey(SysUser user) {
        // Prevent a reseeded account using the same numeric ID from inheriting private documents.
        String identity = user.getUserId() + ":" + user.getCreatedAt();
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(identity.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }

    @ExceptionHandler(ResponseStatusException.class)
    public ResponseEntity<Map<String, String>> apiError(ResponseStatusException cause) {
        return ResponseEntity.status(cause.getStatusCode()).cacheControl(CacheControl.noStore())
                .body(Map.of("detail", cause.getReason()));
    }
}
