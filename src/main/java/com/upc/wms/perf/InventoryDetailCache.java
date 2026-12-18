package com.upc.wms.perf;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.vo.InvInventoryDetailVO;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.Collections;
import java.util.List;

/**
 * 库存明细列表旁路缓存（Cache-Aside）。
 *
 * <p>缓存对象：{@code GET /inventory/list-with-detail} 的明细列表。
 * <ul>
 *     <li>读：先查 Redis，命中直接返回；未命中回源 MySQL 并把结果回填 Redis。</li>
 *     <li>写：任何库存余额变更后删除缓存（evict），下次查询重新回源加载。</li>
 *     <li>降级：Redis 读写异常时不阻断业务，读取失败视为未命中回源，写/删失败仅记录日志。</li>
 * </ul>
 *
 * <p>说明：注入的是 Spring 容器自动配置的 {@link ObjectMapper}，已注册 JavaTimeModule，
 * 可正确序列化/反序列化 VO 中的 LocalDateTime 字段。
 */
@Component
public class InventoryDetailCache {

    private static final Logger log = LoggerFactory.getLogger(InventoryDetailCache.class);

    /** 库存明细列表缓存 key。 */
    public static final String CACHE_KEY = "wms:cache:inv:detail:list";

    private final StringRedisTemplate redisTemplate;
    private final ObjectMapper objectMapper;
    private final Duration ttl;

    public InventoryDetailCache(StringRedisTemplate redisTemplate,
                                ObjectMapper objectMapper,
                                @Value("${wms.perf.cache.detail-ttl-minutes:10}") long ttlMinutes) {
        this.redisTemplate = redisTemplate;
        this.objectMapper = objectMapper;
        this.ttl = Duration.ofMinutes(ttlMinutes);
    }

    /**
     * 读缓存。命中返回列表；未命中或读取异常返回 {@code null}，由调用方回源数据库。
     */
    public List<InvInventoryDetailVO> get() {
        try {
            String json = redisTemplate.opsForValue().get(CACHE_KEY);
            if (json == null || json.isBlank()) {
                log.info("[缓存未命中] 库存明细 key={}，回源查询 MySQL", CACHE_KEY);
                return null;
            }
            List<InvInventoryDetailVO> cached = objectMapper.readValue(json,
                    new TypeReference<List<InvInventoryDetailVO>>() { });
            if (cached == null) {
                log.info("[缓存未命中] 库存明细 key={}，缓存为空，回源查询 MySQL", CACHE_KEY);
                return null;
            }
            log.info("[缓存命中] 库存明细 key={}，记录数={}，直接返回 Redis 数据", CACHE_KEY, cached.size());
            return cached;
        } catch (Exception e) {
            log.warn("库存明细缓存读取失败，降级回源数据库: {}", e.getMessage());
            return null;
        }
    }

    /**
     * 回源后把结果回填缓存，设置过期时间作为兜底，避免脏数据永久驻留。
     */
    public void put(List<InvInventoryDetailVO> list) {
        try {
            String json = objectMapper.writeValueAsString(list == null ? Collections.emptyList() : list);
            redisTemplate.opsForValue().set(CACHE_KEY, json, ttl);
            log.info("[缓存回填] 库存明细 key={}，记录数={}，有效期={}秒",
                    CACHE_KEY, list == null ? 0 : list.size(), ttl.toSeconds());
        } catch (Exception e) {
            log.warn("库存明细缓存写入失败: {}", e.getMessage());
        }
    }

    /**
     * 库存变更后失效缓存。删除是幂等操作，重复调用无副作用。
     */
    public void evict() {
        try {
            Boolean deleted = redisTemplate.delete(CACHE_KEY);
            log.info("[缓存失效] 库存发生变更，key={}，删除缓存={}", CACHE_KEY, Boolean.TRUE.equals(deleted));
        } catch (Exception e) {
            log.warn("库存明细缓存失效失败: {}", e.getMessage());
        }
    }
}
//
