package com.upc.wms.filter;

import jakarta.servlet.AsyncEvent;
import jakarta.servlet.AsyncListener;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.extern.slf4j.Slf4j;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

/** Logs request metadata only; passwords, tokens, bodies and query strings are excluded. */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
@Slf4j
public class OperationLoggingFilter extends OncePerRequestFilter {
    public static final String RESULT_CODE_ATTRIBUTE = OperationLoggingFilter.class.getName() + ".resultCode";

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return "OPTIONS".equalsIgnoreCase(request.getMethod())
                || path.equals("/favicon.ico") || path.startsWith("/assets/");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        RequestLog requestLog = new RequestLog(request, response);
        String previousId = MDC.get("requestId");
        MDC.put("requestId", requestLog.id);
        response.setHeader("X-Request-Id", requestLog.id);
        log.info("[接口开始] {} {}", request.getMethod(), request.getRequestURI());
        try {
            chain.doFilter(request, response);
        } catch (IOException | ServletException | RuntimeException | Error failure) {
            requestLog.complete(failure);
            throw failure;
        } finally {
            try {
                if (request.isAsyncStarted()) {
                    try {
                        request.getAsyncContext().addListener(requestLog);
                    } catch (IllegalStateException alreadyCompleted) {
                        requestLog.complete(null);
                    }
                } else {
                    requestLog.complete(null);
                }
            } finally {
                restoreRequestId(previousId);
            }
        }
    }

    private static void restoreRequestId(String previousId) {
        if (previousId == null) MDC.remove("requestId");
        else MDC.put("requestId", previousId);
    }

    private static class RequestLog implements AsyncListener {
        private final HttpServletRequest request;
        private final HttpServletResponse response;
        private final String id = UUID.randomUUID().toString().substring(0, 12);
        private final long started = System.nanoTime();
        private final AtomicBoolean completed = new AtomicBoolean();
        private volatile Throwable asyncFailure;

        private RequestLog(HttpServletRequest request, HttpServletResponse response) {
            this.request = request;
            this.response = response;
        }

        private void complete(Throwable failure) {
            if (!completed.compareAndSet(false, true)) return;
            String previousId = MDC.get("requestId");
            MDC.put("requestId", id);
            try {
                long elapsed = (System.nanoTime() - started) / 1_000_000;
                if (failure != null) {
                    log.error("[接口异常] {} {}，耗时={}ms，异常类型={}",
                            request.getMethod(), request.getRequestURI(), elapsed, failure.getClass().getSimpleName());
                } else {
                    Object code = request.getAttribute(RESULT_CODE_ATTRIBUTE);
                    log.info("[接口完成] {} {}，HTTP状态={}，业务码={}，耗时={}ms",
                            request.getMethod(), request.getRequestURI(), response.getStatus(),
                            code == null ? "-" : code, elapsed);
                }
            } finally {
                restoreRequestId(previousId);
            }
        }

        @Override
        public void onComplete(AsyncEvent event) { complete(asyncFailure); }

        @Override
        public void onTimeout(AsyncEvent event) {
            asyncFailure = new java.util.concurrent.TimeoutException();
        }

        @Override
        public void onError(AsyncEvent event) { asyncFailure = event.getThrowable(); }

        @Override
        public void onStartAsync(AsyncEvent event) { event.getAsyncContext().addListener(this); }
    }
}
