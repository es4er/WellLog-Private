package com.upc.wms.remote.proxy;

import com.upc.wms.service.InventoryService;
import org.springframework.stereotype.Component;

import java.lang.reflect.Proxy;

/**
 * 库存服务动态代理工厂。
 * 创建 JDK 动态代理代理真实 InventoryService，代理内部持有真实对象并转发调用。
 */
@Component
public class InventoryQueryProxyFactory {

    private final InventoryService inventoryService;

    public InventoryQueryProxyFactory(InventoryService inventoryService) {
        if (inventoryService == null) {
            throw new IllegalArgumentException("InventoryService must not be null");
        }
        this.inventoryService = inventoryService;
    }

    public InventoryService create() {
        return (InventoryService) Proxy.newProxyInstance(
                InventoryService.class.getClassLoader(),
                new Class<?>[]{InventoryService.class},
                new InventoryServiceInvocationHandler(inventoryService));
    }
}
