package com.upc.wms.remote.rmi;

import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.springframework.stereotype.Service;

import java.rmi.RemoteException;
import java.util.ArrayList;
import java.util.List;

/**
 * RMI 远程实现：调用真实 InventoryService 查询库存明细，
 * 将返回的 InvInventoryDetailVO 列表转换为 RmiInventoryDetailDTO 列表后返回给 RMI 客户端。
 */
@Service
public class InventoryRmiQueryImpl implements InventoryRmiQuery {

    private final InventoryService inventoryService;

    public InventoryRmiQueryImpl(InventoryService inventoryService) {
        this.inventoryService = inventoryService;
    }

    @Override
    public List<RmiInventoryDetailDTO> queryInventoryWithDetail() throws RemoteException {
        List<InvInventoryDetailVO> inventoryDetailList = inventoryService.queryInventoryWithDetail();
        List<RmiInventoryDetailDTO> result = new ArrayList<>();
        if (inventoryDetailList == null) {
            return result;
        }
        for (InvInventoryDetailVO vo : inventoryDetailList) {
            RmiInventoryDetailDTO dto = new RmiInventoryDetailDTO();
            dto.setInventoryId(vo.getInventoryId());
            dto.setWarehouseId(vo.getWarehouseId());
            dto.setLocationId(vo.getLocationId());
            dto.setItemId(vo.getItemId());
            dto.setBatchId(vo.getBatchId());
            dto.setItemCode(vo.getItemCode());
            dto.setItemName(vo.getItemName());
            dto.setBatchNo(vo.getBatchNo());
            dto.setLocationCode(vo.getLocationCode());
            dto.setOnhandQty(vo.getOnhandQty());
            dto.setAvailableQty(vo.getAvailableQty());
            dto.setReservedQty(vo.getReservedQty());
            dto.setFrozenQty(vo.getFrozenQty());
            dto.setInventoryStatus(vo.getInventoryStatus());
            dto.setLastTxnAt(vo.getLastTxnAt());
            result.add(dto);
        }
        return result;
    }
}
