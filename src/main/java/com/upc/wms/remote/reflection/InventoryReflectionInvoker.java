package com.upc.wms.remote.reflection;

import com.upc.wms.service.InventoryService;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.springframework.stereotype.Component;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * 库存查询反射调用器。
 * 通过 Spring 容器注入的 InventoryService，使用 Java 反射 Method.invoke 调用
 * InventoryService#queryInventoryWithDetail，并返回库存明细列表。
 */
@Component
public class InventoryReflectionInvoker {

    private final InventoryService inventoryService;

    public InventoryReflectionInvoker(InventoryService inventoryService) {
        this.inventoryService = inventoryService;
    }

    /**
     * 通过反射调用 InventoryService#queryInventoryWithDetail()。
     */
    public List<InvInventoryDetailVO> invokeQueryInventoryWithDetail() {
        Method method;
        try {
            method = InventoryService.class.getMethod("queryInventoryWithDetail");
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("未找到 InventoryService 的 queryInventoryWithDetail 方法", e);
        }

        try {
            Object result = method.invoke(inventoryService);

            if (result == null) {
                return Collections.emptyList();
            }
            if (!(result instanceof List<?> resultList)) {
                throw new IllegalStateException(
                        "queryInventoryWithDetail 的返回值应为 List<InvInventoryDetailVO>，实际为: " + result.getClass().getName());
            }

            List<InvInventoryDetailVO> details = new ArrayList<>(resultList.size());
            for (Object item : resultList) {
                if (!(item instanceof InvInventoryDetailVO)) {
                    throw new IllegalStateException(
                            "queryInventoryWithDetail 返回的列表元素应为 InvInventoryDetailVO，实际为: "
                                    + (item == null ? "null" : item.getClass().getName()));
                }
                details.add((InvInventoryDetailVO) item);
            }
            return details;
        } catch (IllegalAccessException e) {
            throw new IllegalStateException("反射调用 InventoryService.queryInventoryWithDetail 失败", e);
        } catch (InvocationTargetException e) {
            Throwable cause = e.getCause();
            if (cause instanceof RuntimeException runtimeException) {
                throw runtimeException;
            }
            if (cause instanceof Error error) {
                throw error;
            }
            throw new IllegalStateException("反射调用 InventoryService.queryInventoryWithDetail 失败，未找到业务异常根因", cause);
        }
    }
}
