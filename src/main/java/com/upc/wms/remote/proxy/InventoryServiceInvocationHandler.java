package com.upc.wms.remote.proxy;

import com.upc.wms.service.InventoryService;
import lombok.extern.slf4j.Slf4j;

import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;

/**
 * 库存服务动态代理调用处理器。
 * 通过 JDK 动态代理调用真实 InventoryService，记录方法耗时与执行状态。
 */
@Slf4j
public class InventoryServiceInvocationHandler implements InvocationHandler {

    private final InventoryService target;

    public InventoryServiceInvocationHandler(InventoryService target) {
        if (target == null) {
            throw new IllegalArgumentException("InventoryService target must not be null");
        }
        this.target = target;
    }

    @Override
    public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
        long startTime = System.nanoTime();
        boolean success = false;
        try {
            Object result = method.invoke(target, args);
            success = true;
            return result;
        } catch (InvocationTargetException e) {
            Throwable cause = e.getCause();
            if (cause instanceof RuntimeException runtimeException) {
                throw runtimeException;
            }
            if (cause instanceof Error error) {
                throw error;
            }
            throw new RuntimeException(cause);
        } finally {
            long costMs = (System.nanoTime() - startTime) / 1_000_000L;
            if (success) {
                log.info("InventoryService.{} invoked, status {}, cost {} ms", method.getName(), "SUCCESS", costMs);
            } else {
                log.error("InventoryService.{} invoked, status {}, cost {} ms", method.getName(), "THROW", costMs);
            }
        }
    }
}
