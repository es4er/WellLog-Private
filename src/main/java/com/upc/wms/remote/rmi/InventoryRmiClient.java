package com.upc.wms.remote.rmi;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.rmi.NotBoundException;
import java.rmi.RemoteException;
import java.rmi.registry.LocateRegistry;
import java.rmi.registry.Registry;
import java.util.List;

/**
 * RMI 客户端：通过 Registry 查找远程 InventoryRmiQuery 服务，并通过 RMI Stub 执行远程调用。
 * 不持有服务端实现，不访问 InventoryService，严格走 RMI 远程调用链路。
 */
@Slf4j
@Component
public class InventoryRmiClient {

    private final String host;
    private final int registryPort;
    private final String serviceName;

    public InventoryRmiClient(@Value("${rmi.client.host:127.0.0.1}") String host,
                              @Value("${rmi.client.registry-port:1099}") int registryPort,
                              @Value("${rmi.client.service-name:InventoryRmiQuery}") String serviceName) {
        this.host = host;
        this.registryPort = registryPort;
        this.serviceName = serviceName;
    }

    public List<RmiInventoryDetailDTO> queryInventoryWithDetail() {
        try {
            Registry registry = LocateRegistry.getRegistry(host, registryPort);
            InventoryRmiQuery inventoryRmiQuery = (InventoryRmiQuery) registry.lookup(serviceName);
            return inventoryRmiQuery.queryInventoryWithDetail();
        } catch (NotBoundException e) {
            log.error("RMI 客户端查询失败，服务未绑定: {}", serviceName, e);
            throw new IllegalStateException("RMI 服务未绑定: " + serviceName, e);
        } catch (RemoteException e) {
            log.error("RMI 客户端查询失败: {}", serviceName, e);
            throw new IllegalStateException("RMI 远程调用失败: " + serviceName, e);
        }
    }
}
