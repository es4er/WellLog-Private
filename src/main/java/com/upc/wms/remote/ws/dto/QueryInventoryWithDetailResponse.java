package com.upc.wms.remote.ws.dto;

import jakarta.xml.bind.annotation.XmlAccessType;
import jakarta.xml.bind.annotation.XmlAccessorType;
import jakarta.xml.bind.annotation.XmlElement;
import jakarta.xml.bind.annotation.XmlElementWrapper;
import jakarta.xml.bind.annotation.XmlRootElement;

import java.util.ArrayList;
import java.util.List;

/**
 * SOAP 响应：查询库存明细结果。
 * 响应根元素为 queryInventoryWithDetailResponse，可重复的库存明细元素为 inventoryDetail。
 */
@XmlAccessorType(XmlAccessType.FIELD)
@XmlRootElement(name = "queryInventoryWithDetailResponse", namespace = "http://ws.remote.wms.upc.com/")
public class QueryInventoryWithDetailResponse {

    @XmlElementWrapper(name = "inventoryDetail", namespace = "http://ws.remote.wms.upc.com/")
    @XmlElement(name = "inventoryDetail", namespace = "http://ws.remote.wms.upc.com/")
    private List<WsInventoryDetailDTO> inventoryDetail = new ArrayList<>();

    public QueryInventoryWithDetailResponse() {
    }

    public QueryInventoryWithDetailResponse(List<WsInventoryDetailDTO> inventoryDetail) {
        this.inventoryDetail = inventoryDetail;
    }

    public List<WsInventoryDetailDTO> getInventoryDetail() {
        return inventoryDetail;
    }

    public void setInventoryDetail(List<WsInventoryDetailDTO> inventoryDetail) {
        this.inventoryDetail = inventoryDetail;
    }
}
