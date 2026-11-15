package com.upc.wms.remote.ws.client;

import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;

import java.util.List;

/**
 * Web Service 客户端：库存明细查询。
 * 仅通过 SOAP 远程调用查询库存明细，不触碰任何库存写入逻辑。
 */
public interface InventoryWsClient {

    List<WsInventoryDetailDTO> queryInventoryWithDetail();
}
