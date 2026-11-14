package com.upc.wms.remote.ws.dto;

import jakarta.xml.bind.annotation.XmlAccessType;
import jakarta.xml.bind.annotation.XmlAccessorType;
import jakarta.xml.bind.annotation.XmlRootElement;

/**
 * SOAP 请求：查询库存明细（无参数，空请求体）。
 * 对应 XSD 中的 queryInventoryWithDetailRequest。
 */
@XmlAccessorType(XmlAccessType.FIELD)
@XmlRootElement(name = "queryInventoryWithDetailRequest", namespace = "http://ws.remote.wms.upc.com/")
public class QueryInventoryWithDetailRequest {
}
