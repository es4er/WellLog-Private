package com.upc.wms.perf;

import org.aspectj.lang.ProceedingJoinPoint;
import org.aspectj.lang.annotation.Around;
import org.aspectj.lang.annotation.Aspect;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/**
 * 读写分离切面：拦截 {@link Slave} 注解，把当前线程数据源切到从库，执行完毕后清理上下文。
 */
@Aspect
@Component
public class SlaveDataSourceAspect {

    private static final Logger log = LoggerFactory.getLogger(SlaveDataSourceAspect.class);

    @Around("@annotation(com.upc.wms.perf.Slave) || @within(com.upc.wms.perf.Slave)")
    public Object routeToSlave(ProceedingJoinPoint point) throws Throwable {
        DataSourceContextHolder.set(DataSourceType.SLAVE);
        log.info("[读写分离] 只读方法切到从库 SLAVE -> {}", point.getSignature().toShortString());
        try {
            return point.proceed();
        } finally {
            // 线程池复用前清理，避免下一个请求误走从库
            DataSourceContextHolder.clear();
        }
    }
}
