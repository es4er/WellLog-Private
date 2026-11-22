package com.upc.wms.perf;

/**
 * 数据源类型：主库（写）/ 从库（读）。
 */
public enum DataSourceType {

    /** 主库：承载增删改，以及未显式标注走从库的请求。 */
    MASTER,

    /** 从库：承载只读查询。 */
    SLAVE
}
