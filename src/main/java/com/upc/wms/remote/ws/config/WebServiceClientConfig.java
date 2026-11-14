package com.upc.wms.remote.ws.config;

import com.upc.wms.remote.ws.auth.JwtAuthorizationClientInterceptor;
import com.upc.wms.remote.ws.auth.NoRedirectHttpUrlConnectionMessageSender;
import com.upc.wms.remote.ws.auth.WsAuthTokenProvider;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.ws.client.core.WebServiceTemplate;
import org.springframework.ws.client.support.interceptor.ClientInterceptor;
import org.springframework.ws.soap.saaj.SaajSoapMessageFactory;
import org.springframework.ws.soap.SoapVersion;

@Configuration
public class WebServiceClientConfig {

    @Bean
    public Jaxb2Marshaller inventoryWsJaxb2Marshaller() {
        Jaxb2Marshaller marshaller = new Jaxb2Marshaller();
        marshaller.setClassesToBeBound(
                QueryInventoryWithDetailRequest.class,
                QueryInventoryWithDetailResponse.class,
                WsInventoryDetailDTO.class
        );
        return marshaller;
    }

    /**
     * SOAP 客户端禁止重定向发送器。
     * 仅在 {@code wms.webservice.client.auth.enabled=true} 时注册，
     * 避免禁用认证时改变原有客户端行为。
     */
    @Bean
    @ConditionalOnProperty(prefix = "wms.webservice.client.auth", name = "enabled", havingValue = "true")
    public NoRedirectHttpUrlConnectionMessageSender inventoryWsNoRedirectMessageSender() {
        return new NoRedirectHttpUrlConnectionMessageSender();
    }

    /**
     * SOAP 客户端 JWT 授权拦截器。
     * 复用由 {@code @Component} 管理的 {@link WsAuthTokenProvider}，此处不重复注册 Provider。
     */
    @Bean
    @ConditionalOnProperty(prefix = "wms.webservice.client.auth", name = "enabled", havingValue = "true")
    public JwtAuthorizationClientInterceptor inventoryWsJwtAuthorizationInterceptor(
            WsAuthTokenProvider wsAuthTokenProvider) {
        return new JwtAuthorizationClientInterceptor(wsAuthTokenProvider);
    }

    @Bean
    public WebServiceTemplate inventoryWsWebServiceTemplate(
            Jaxb2Marshaller marshaller,
            ObjectProvider<NoRedirectHttpUrlConnectionMessageSender> noRedirectMessageSender,
            ObjectProvider<JwtAuthorizationClientInterceptor> jwtAuthorizationInterceptor,
            @Value("${wms.webservice.client.default-uri:http://localhost:8088/inventory/ws}") String defaultUri) {
        WebServiceTemplate webServiceTemplate = new WebServiceTemplate();
        webServiceTemplate.setMarshaller(marshaller);
        webServiceTemplate.setUnmarshaller(marshaller);
        SaajSoapMessageFactory messageFactory = new SaajSoapMessageFactory();
        messageFactory.setSoapVersion(SoapVersion.SOAP_11);
        // 手工创建的工厂不会走 Spring 生命周期，必须显式初始化底层 SAAJ MessageFactory
        messageFactory.afterPropertiesSet();
        webServiceTemplate.setMessageFactory(messageFactory);
        webServiceTemplate.setDefaultUri(defaultUri);

        // 认证未启用时两个 Provider 均为空，模板保持 Spring-WS 默认行为
        noRedirectMessageSender.ifAvailable(webServiceTemplate::setMessageSender);
        jwtAuthorizationInterceptor.ifAvailable(interceptor ->
                webServiceTemplate.setInterceptors(new ClientInterceptor[]{interceptor}));
        return webServiceTemplate;
    }
}
