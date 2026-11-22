package com.upc.wms.perf;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;

import javax.sql.DataSource;
import java.util.HashMap;
import java.util.Map;

/**
 * 读写分离数据源配置。
 *
 * <p>构建主库 / 从库两个 Hikari 连接池，包成 {@link RoutingDataSource} 动态路由：
 * <ul>
 *     <li>默认（含所有写操作）走主库 {@link DataSourceType#MASTER}；</li>
 *     <li>被 {@link Slave} 标注的只读方法走从库 {@link DataSourceType#SLAVE}。</li>
 * </ul>
 *
 * <p>开关 {@code wms.perf.read-replica.enabled}：
 * <ul>
 *     <li>{@code false}（默认，基线/单机开发）：从库直接复用主库连接池，行为与单库一致；</li>
 *     <li>{@code true}：启用独立从库，只读请求路由到 {@code spring.datasource.slave.url}。</li>
 * </ul>
 */
@Configuration
public class PerfDataSourceConfig {

    private static final Logger log = LoggerFactory.getLogger(PerfDataSourceConfig.class);

    @Bean
    @Primary
    public DataSource dataSource(
            @Value("${spring.datasource.master.url}") String masterUrl,
            @Value("${spring.datasource.master.username:root}") String masterUsername,
            @Value("${spring.datasource.master.password:}") String masterPassword,
            @Value("${spring.datasource.slave.url:}") String slaveUrl,
            @Value("${spring.datasource.slave.username:root}") String slaveUsername,
            @Value("${spring.datasource.slave.password:}") String slavePassword,
            @Value("${wms.perf.read-replica.enabled:false}") boolean readReplicaEnabled) {

        DataSource master = hikari(masterUrl, masterUsername, masterPassword, "wms-master");
        DataSource slave = readReplicaEnabled && !slaveUrl.isBlank()
                ? hikari(slaveUrl, slaveUsername, slavePassword, "wms-slave")
                : master;

        Map<Object, Object> targets = new HashMap<>();
        targets.put(DataSourceType.MASTER, master);
        targets.put(DataSourceType.SLAVE, slave);

        RoutingDataSource routing = new RoutingDataSource();
        routing.setTargetDataSources(targets);
        routing.setDefaultTargetDataSource(master);
        routing.afterPropertiesSet();

        log.info("[读写分离] 数据源初始化完成 | 开关 read-replica.enabled={} | master={} | slave={}",
                readReplicaEnabled, masterUrl, readReplicaEnabled ? slaveUrl : "未启用（复用主库）");
        return routing;
    }

    private HikariDataSource hikari(String url, String username, String password, String poolName) {
        HikariConfig cfg = new HikariConfig();
        cfg.setPoolName(poolName);
        cfg.setJdbcUrl(url);
        cfg.setUsername(username);
        cfg.setPassword(password);
        cfg.setDriverClassName("com.mysql.cj.jdbc.Driver");
        cfg.setMaximumPoolSize(10);
        return new HikariDataSource(cfg);
    }
}
