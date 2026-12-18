package com.upc.wms.filter;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.OperationResultLoggingAdvice;
import com.upc.wms.common.Result;
import com.upc.wms.common.ResultCode;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import jakarta.servlet.ServletException;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class OperationLoggingFilterTest {
    private final OperationLoggingFilter filter = new OperationLoggingFilter();
    private final Logger logger = (Logger) LoggerFactory.getLogger(OperationLoggingFilter.class);
    private ListAppender<ILoggingEvent> appender;
    private MockMvc mvc;

    @BeforeEach
    void setUp() {
        appender = new ListAppender<>();
        appender.start();
        logger.addAppender(appender);
        mvc = MockMvcBuilders.standaloneSetup(new SampleController())
                .setControllerAdvice(new OperationResultLoggingAdvice()).addFilters(filter).build();
    }

    @AfterEach
    void tearDown() {
        logger.detachAppender(appender);
        appender.stop();
        MDC.remove("requestId");
    }

    @Test
    void recordsOperationWithoutLeakingQueryBodyHeadersOrResponseData() throws Exception {
        MDC.put("requestId", "outer-request");
        var response = mvc.perform(get("/log-test?password=query-secret")
                        .header("Authorization", "Bearer header-secret")
                        .content("body-secret"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value("response-secret"))
                .andReturn().getResponse();

        assertThat(messages()).hasSize(2);
        assertThat(String.join("\n", messages()))
                .contains("[接口开始] GET /log-test", "[接口完成] GET /log-test", "业务码=200")
                .doesNotContain("query-secret", "header-secret", "body-secret", "response-secret");
        assertThat(response.getHeader("X-Request-Id")).isNotBlank().isNotEqualTo("outer-request");
        assertThat(MDC.get("requestId")).isEqualTo("outer-request");
    }

    @Test
    void distinguishesBusinessFailureFromHttpSuccess() throws Exception {
        mvc.perform(get("/log-failure")).andExpect(status().isOk()).andExpect(jsonPath("$.code").value(500));
        assertThat(messages().get(1)).contains("HTTP状态=200", "业务码=500");
    }

    @Test
    void recordsAuthenticationFailureEvenWhenControllerIsNotCalled() throws Exception {
        JwtAuthenticationFilter authentication = new JwtAuthenticationFilter(
                mock(JwtUtil.class), new ObjectMapper(), mock(LoginSessionStore.class));
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/inventory/list-with-detail");
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, (req, res) -> authentication.doFilter(req, res,
                (ignoredRequest, ignoredResponse) -> { throw new AssertionError("Controller must not run"); }));

        assertThat(messages().get(1)).contains("业务码=" + ResultCode.TOKEN_ERROR.getCode());
        assertThat(MDC.get("requestId")).isNull();
    }

    @Test
    void asyncRequestOnlyCompletesWhenStreamActuallyFinishes() throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest("GET", "/stream");
        request.setAsyncSupported(true);
        MockHttpServletResponse response = new MockHttpServletResponse();

        filter.doFilter(request, response, (req, res) -> req.startAsync(req, res));

        assertThat(messages()).hasSize(1);
        assertThat(MDC.get("requestId")).isNull();
        request.getAsyncContext().complete();
        assertThat(messages()).hasSize(2);
        assertThat(messages().get(1)).contains("[接口完成] GET /stream");
        assertThat(MDC.get("requestId")).isNull();
    }

    @Test
    void unexpectedFailureIsLoggedOnceAndRethrown() {
        MockHttpServletRequest request = new MockHttpServletRequest("POST", "/broken");
        MockHttpServletResponse response = new MockHttpServletResponse();

        assertThatThrownBy(() -> filter.doFilter(request, response,
                (req, res) -> { throw new ServletException("private-error-details"); }))
                .isInstanceOf(ServletException.class);

        assertThat(messages()).hasSize(2);
        assertThat(messages().get(1)).contains("[接口异常] POST /broken", "ServletException")
                .doesNotContain("private-error-details");
        assertThat(MDC.get("requestId")).isNull();
    }

    private List<String> messages() {
        return appender.list.stream().map(ILoggingEvent::getFormattedMessage).toList();
    }

    @RestController
    static class SampleController {
        @GetMapping("/log-test")
        public Result<String> success() { return Result.success("response-secret"); }

        @GetMapping("/log-failure")
        public Result<Void> failure() { return Result.error("private-business-details"); }
    }
}
