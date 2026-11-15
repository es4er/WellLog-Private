package com.upc.wms.remote.ws.client;

import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import org.springframework.ws.client.core.WebServiceTemplate;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

/**
 * Web Service 客户端实现：基于 Spring Web Services WebServiceTemplate 的 SOAP 调用。
 * 复用服务端契约 DTO（含 @XmlRootElement 与 namespace），
 * 仅执行库存明细查询，不修改服务端任何库存业务逻辑。
 */
@Service
public class InventoryWsClientImpl implements InventoryWsClient {

    private final WebServiceTemplate webServiceTemplate;

    public InventoryWsClientImpl(WebServiceTemplate webServiceTemplate) {
        this.webServiceTemplate = webServiceTemplate;
    }

    @Override
    public List<WsInventoryDetailDTO> queryInventoryWithDetail() {
        QueryInventoryWithDetailRequest request = new QueryInventoryWithDetailRequest();
        Object responseObject = webServiceTemplate.marshalSendAndReceive(webServiceTemplate.getDefaultUri(), request);
        QueryInventoryWithDetailResponse response = (QueryInventoryWithDetailResponse) responseObject;

        List<WsInventoryDetailDTO> result = new ArrayList<>();
        if (response != null && response.getInventoryDetail() != null) {
            result.addAll(response.getInventoryDetail());
        }
        return result;
    }
}
