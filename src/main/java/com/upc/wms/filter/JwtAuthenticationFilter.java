package com.upc.wms.filter;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.common.ResultCode;
import com.upc.wms.common.ResultData;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtConstants;
import com.upc.wms.util.JwtUtil;
import io.jsonwebtoken.Claims;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;

@Component
@RequiredArgsConstructor
public class JwtAuthenticationFilter extends OncePerRequestFilter {
    public static final String SESSION_FINGERPRINT = "wmsSessionFingerprint";
    public static final String SESSION_CLAIMS = "wmsSessionClaims";

    private final JwtUtil jwtUtil;
    private final ObjectMapper objectMapper;
    private final LoginSessionStore sessions;

    private static final String[] EXCLUDE_PATHS = {
            "/user/login",
            "/user/face/config",
            "/user/face/status",
            "/user/face/login/challenge",
            "/user/face/login",
            "/register/**",
            "/swagger-ui/**",
            "/v3/api-docs/**",
            "/error",
            "/swagger-ui/",
            "/swagger-ui.html",
            "/v3/api-docs",
            "/webjars/swagger-ui/**",
            "/upload/**",
            "/captcha/**",
            "/temp/**",
            "/favicon.ico",
            "/perf/instance"
    };

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        if ("OPTIONS".equalsIgnoreCase(request.getMethod())) {
            return true;
        }
        String requestPath = request.getRequestURI().substring(request.getContextPath().length());
        // Browsers authenticate this WebSocket in its first message. Its handler
        // sends no business data until JWT, session and role checks have passed.
        if ("/ws/operations-screen".equals(requestPath)
                && "websocket".equalsIgnoreCase(request.getHeader("Upgrade"))) {
            return true;
        }
        for (String exclude : EXCLUDE_PATHS) {
            if (requestPath.matches(exclude.replace("/**", ".*"))) {
                return true;
            }
        }
        return false;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String token = jwtUtil.extractTokenFromHeader(request.getHeader(JwtConstants.JWT_HEADER));
        if (!StringUtils.hasText(token)) {
            writeError(request, response, ResultData.fail(ResultCode.TOKEN_ERROR));
            return;
        }

        Claims claims;
        Long userId;
        try {
            claims = jwtUtil.parseToken(token);
            userId = claims.get("userId", Long.class);
            if (userId == null || claims.getExpiration() == null) {
                writeError(request, response, ResultData.fail(ResultCode.TOKEN_ERROR));
                return;
            }
        } catch (Exception e) {
            writeError(request, response, ResultData.fail(ResultCode.TOKEN_ERROR));
            return;
        }

        String fingerprint = sessions.fingerprint(token);
        try {
            java.time.Instant issuedAt = claims.getIssuedAt() == null ? null : claims.getIssuedAt().toInstant();
            if (!sessions.isAllowed(fingerprint, JwtUtil.isFaceSession(claims), userId, issuedAt)) {
                writeError(request, response, ResultData.fail(ResultCode.TOKEN_ERROR));
                return;
            }
        } catch (BusinessException e) {
            writeError(request, response, ResultData.fail(e.getCode(), e.getMessage()));
            return;
        }

        request.setAttribute("userId", userId);
        request.setAttribute(SESSION_FINGERPRINT, fingerprint);
        request.setAttribute(SESSION_CLAIMS, claims);
        chain.doFilter(request, response);
    }

    private void writeError(HttpServletRequest request, HttpServletResponse response, ResultData<Void> result) throws IOException {
        // Authentication failures bypass controllers and ResponseBodyAdvice.
        request.setAttribute(OperationLoggingFilter.RESULT_CODE_ATTRIBUTE, result.getCode());
        response.setContentType("application/json");
        response.setCharacterEncoding("UTF-8");
        objectMapper.writeValue(response.getWriter(), result);
    }
}
