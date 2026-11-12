package com.upc.wms.remote.rmi;

import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.rmi.registry.LocateRegistry;
import java.rmi.registry.Registry;
import java.rmi.RemoteException;
import java.rmi.server.UnicastRemoteObject;
import java.net.UnknownHostException;

/**
 * RMI 服务端注册组件。
 * 应用启动时创建 Registry、导出 InventoryRmiQueryImpl、绑定服务名 InventoryRmiQuery；
 * 应用关闭时解绑服务并释放远程对象，避免资源泄漏。
 */
@Slf4j
@Component
public class InventoryRmiServer {

    private final InventoryRmiQueryImpl inventoryRmiQuery;
    private final int registryPort;
    private final int servicePort;
    private final String serviceName;
    private Registry registry;

    public InventoryRmiServer(InventoryRmiQueryImpl inventoryRmiQuery,
                              @Value("${rmi.server.registry-port:1099}") int registryPort,
                              @Value("${rmi.server.service-port:1100}") int servicePort,
                              @Value("${rmi.service.name:InventoryRmiQuery}") String serviceName) {
        this.inventoryRmiQuery = inventoryRmiQuery;
        this.registryPort = registryPort;
        this.servicePort = servicePort;
        this.serviceName = serviceName;
    }

    @PostConstruct
    public void start() {
        try {
            registry = LocateRegistry.createRegistry(registryPort);
            UnicastRemoteObject.exportObject(inventoryRmiQuery, servicePort);
            registry.rebind(serviceName, inventoryRmiQuery);
            String host = java.net.InetAddress.getLocalHost().getHostName();
            log.info("RMI 服务注册成功: rmi://{}:{}/{}", host, registryPort, serviceName);
        } catch (RemoteException e) {
            throw new IllegalStateException("RMI 服务注册失败", e);
        } catch (UnknownHostException e) {
            throw new IllegalStateException("RMI 服务注册失败", e);
        }
    }

    @PreDestroy
    public void stop() {
        if (inventoryRmiQuery == null) {
            return;
        }
        if (registry != null) {
            try {
                registry.unbind(serviceName);
                log.info("RMI 服务已解绑: {}", serviceName);
            } catch (Exception e) {
                log.warn("RMI 服务解绑失败: {}", serviceName, e);
            }
        }
        try {
            UnicastRemoteObject.unexportObject(inventoryRmiQuery, false);
            log.info("RMI 远程对象已释放: {}", servicePort);
        } catch (Exception e) {
            log.warn("RMI 远程对象释放失败: {}", servicePort, e);
        }
        log.info("RMI 服务端已停止: {}", serviceName);
    }
}
