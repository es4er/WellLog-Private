package com.upc.wms.remote.ws.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.io.ClassPathResource;
import org.springframework.ws.wsdl.wsdl11.DefaultWsdl11Definition;
import org.springframework.xml.xsd.SimpleXsdSchema;
import org.springframework.xml.xsd.XsdSchema;

@Configuration
public class WebServiceConfig {

    @Bean
    public XsdSchema inventoryWsSchema() {
        return new SimpleXsdSchema(new ClassPathResource("wsdl/InventoryWsService.xsd"));
    }

    @Bean
    public DefaultWsdl11Definition inventoryWs(XsdSchema inventoryWsSchema) {
        DefaultWsdl11Definition wsdl11Definition = new DefaultWsdl11Definition();
        wsdl11Definition.setPortTypeName("InventoryWsServicePortType");
        wsdl11Definition.setServiceName("InventoryWsService");
        wsdl11Definition.setTargetNamespace("http://ws.remote.wms.upc.com/");
        wsdl11Definition.setCreateSoap11Binding(true);
        wsdl11Definition.setCreateSoap12Binding(false);
        wsdl11Definition.setSchema(inventoryWsSchema);
        return wsdl11Definition;
    }
}
