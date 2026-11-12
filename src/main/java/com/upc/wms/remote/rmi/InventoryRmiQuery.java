package com.upc.wms.remote.rmi;

import java.rmi.Remote;
import java.rmi.RemoteException;
import java.util.List;

/**
 * 库存远程查询服务接口（RMI）。
 * 定义库存查询的远程暴露方法，供 RMI 客户端调用。
 */
public interface InventoryRmiQuery extends Remote {

    List<RmiInventoryDetailDTO> queryInventoryWithDetail() throws RemoteException;
}
