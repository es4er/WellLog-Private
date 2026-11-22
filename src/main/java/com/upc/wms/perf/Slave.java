package com.upc.wms.perf;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

/**
 * 标注在只读 Service 方法上：该方法的数据库访问路由到从库。
 *
 * <p>由 {@link SlaveDataSourceAspect} 拦截，方法执行期间把上下文切到 {@link DataSourceType#SLAVE}，
 * 方法结束后还原。标注在类上时对类内所有方法生效。
 */
@Target({ElementType.METHOD, ElementType.TYPE})
@Retention(RetentionPolicy.RUNTIME)
public @interface Slave {
}
