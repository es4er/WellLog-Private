package com.upc.wms.service.face;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.FaceConsent;
import com.upc.wms.mapper.FaceConsentMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 人脸采集授权记录服务。
 * <p>
 * 保存隐私说明版本、授权时间与用途，并在本人撤销/管理员清除时记录撤回时间。
 * 授权记录只存元数据，不保存照片与向量，供个人中心展示与审计核实。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class FaceConsentService {

    /** 隐私说明版本：修改说明文案时需递增，用于区分不同时期的授权范围 */
    public static final String CONSENT_VERSION = "1.0";
    /** 采集用途说明 */
    public static final String PURPOSE = "用于工作台人脸登录的身份核验";

    private final FaceConsentMapper mapper;

    /** 录入/重录成功后记录本次授权（覆盖旧版本，清除撤回标记，恢复允许登录）。 */
    public void recordConsent(Long userId) {
        FaceConsent existing = find(userId);
        LocalDateTime now = LocalDateTime.now();
        if (existing == null) {
            FaceConsent consent = new FaceConsent();
            consent.setUserId(userId);
            consent.setConsentVersion(CONSENT_VERSION);
            consent.setPurpose(PURPOSE);
            consent.setConsentedAt(now);
            consent.setEnabled(1);
            mapper.insert(consent);
        } else {
            // 显式 set 撤回标记为 null（updateById 默认忽略 null 字段，用字符串列名 UpdateWrapper 强制清除）
            mapper.update(null, new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<FaceConsent>()
                    .eq("user_id", userId)
                    .set("consent_version", CONSENT_VERSION)
                    .set("purpose", PURPOSE)
                    .set("consented_at", now)
                    .set("revoked_at", null)
                    .set("enabled", 1));
        }
    }

    /** 本人撤销或管理员清除人脸登记时记录撤回时间。 */
    public void revokeConsent(Long userId) {
        FaceConsent existing = find(userId);
        if (existing != null && existing.getRevokedAt() == null) {
            existing.setRevokedAt(LocalDateTime.now());
            mapper.updateById(existing);
        }
    }

    /** 设置人脸登录自主开关（暂停/恢复），仅变更 enabled，模板保留。 */
    public void setEnabled(Long userId, boolean enabled) {
        FaceConsent existing = find(userId);
        if (existing == null || existing.getRevokedAt() != null) {
            throw new BusinessException(404, "尚未登记人脸");
        }
        mapper.update(null, new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<FaceConsent>()
                .eq("user_id", userId)
                .set("enabled", enabled ? 1 : 0));
    }

    /** 判断账号当前是否允许人脸登录（未登记、已撤回或已暂停均返回 false）。 */
    public boolean isEnabled(Long userId) {
        FaceConsent existing = find(userId);
        return existing != null && existing.getRevokedAt() == null
                && !Integer.valueOf(0).equals(existing.getEnabled());
    }

    /** 查询账号当前的授权记录；未登记过返回 null。 */
    public FaceConsent find(Long userId) {
        return mapper.selectOne(new LambdaQueryWrapper<FaceConsent>()
                .eq(FaceConsent::getUserId, userId));
    }

    /** 批量查询多个账号的授权记录，返回 userId → FaceConsent 映射（用于用户列表汇总登记状态）。 */
    public Map<Long, FaceConsent> findByUserIds(java.util.Collection<Long> userIds) {
        if (userIds == null || userIds.isEmpty()) {
            return java.util.Collections.emptyMap();
        }
        return mapper.selectList(new LambdaQueryWrapper<FaceConsent>()
                        .in(FaceConsent::getUserId, userIds))
                .stream()
                .collect(java.util.stream.Collectors.toMap(FaceConsent::getUserId, c -> c, (a, b) -> a));
    }
}
