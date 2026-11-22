package com.upc.wms.perf;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.datasource.lookup.AbstractRoutingDataSource;

/**
 * 动态路由数据源：按 {@link DataSourceContextHolder} 中当前线程的标记，
 * 把连接分配给主库或从库。
 *
 * <p>每次取连接时打印实际使用的数据源，便于验证读写分离是否生效。
 */
public class RoutingDataSource extends AbstractRoutingDataSource {

    private static final Logger log = LoggerFactory.getLogger(RoutingDataSource.class);

    @Override
    protected Object determineCurrentLookupKey() {
        DataSourceType type = DataSourceContextHolder.get();
        log.info("[读写分离] 当前使用数据源: {}", type);
        return type;
    }
}
