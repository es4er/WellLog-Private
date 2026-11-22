package com.upc.wms.perf;

/**
 * 数据源上下文持有者：基于 ThreadLocal 记录当前线程使用哪个数据源。
 *
 * <p>每个请求线程独立持有自己的路由标记，线程结束时必须 {@link #clear()}，
 * 避免线程池复用导致数据源串号。
 */
public final class DataSourceContextHolder {

    private static final ThreadLocal<DataSourceType> CONTEXT = new ThreadLocal<>();

    private DataSourceContextHolder() {
    }

    /** 设置当前线程数据源类型。 */
    public static void set(DataSourceType type) {
        CONTEXT.set(type);
    }

    /** 获取当前线程数据源类型，未设置时默认走主库。 */
    public static DataSourceType get() {
        return CONTEXT.get() == null ? DataSourceType.MASTER : CONTEXT.get();
    }

    /** 清除当前线程路由标记（务必在 finally 中调用）。 */
    public static void clear() {
        CONTEXT.remove();
    }
}
