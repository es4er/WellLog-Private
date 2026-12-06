package com.upc.wms.service.face;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.upc.wms.entity.FaceConsent;
import com.upc.wms.entity.FaceReEnroll;
import com.upc.wms.entity.SysAuditLog;
import com.upc.wms.entity.SysUser;
import com.upc.wms.mapper.FaceConsentMapper;
import com.upc.wms.mapper.FaceReEnrollMapper;
import com.upc.wms.mapper.SysAuditLogMapper;
import com.upc.wms.mapper.SysUserMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;

/**
 * 人脸模块运行统计（管理员看板）。
 * <p>
 * 提供登记覆盖率、待重录数量、失败趋势等汇总指标，不返回照片与向量。
 */
@Service
@RequiredArgsConstructor
public class FaceStatsService {

    private final FaceConsentMapper consentMapper;
    private final FaceReEnrollMapper reEnrollMapper;
    private final SysUserMapper userMapper;
    private final SysAuditLogMapper auditLogMapper;

    public FaceStats stats() {
        long totalUsers = userMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                .eq(SysUser::getDeletedFlag, 0)
                .eq(SysUser::getUserStatus, "ENABLED"));
        long enrolledUsers = consentMapper.selectCount(new LambdaQueryWrapper<FaceConsent>()
                .isNull(FaceConsent::getRevokedAt)
                .ne(FaceConsent::getEnabled, 0));

        List<FaceReEnroll> pending = reEnrollMapper.selectList(new LambdaQueryWrapper<FaceReEnroll>()
                .eq(FaceReEnroll::getStatus, FaceReEnrollService.STATUS_PENDING));

        LocalDate today = LocalDate.now();
        LocalDateTime since = today.minusDays(6).atStartOfDay();
        List<SysAuditLog> recentFail = auditLogMapper.selectList(new LambdaQueryWrapper<SysAuditLog>()
                .ge(SysAuditLog::getOperatedAt, since)
                .eq(SysAuditLog::getOperationResult, "FAIL"));

        TreeMap<LocalDate, Long> trend = new TreeMap<>();
        for (int i = 6; i >= 0; i--) {
            trend.put(today.minusDays(i), 0L);
        }
        long failureTotal = 0;
        for (SysAuditLog log : recentFail) {
            if (!isFaceRelated(log) || log.getOperatedAt() == null) continue;
            failureTotal++;
            trend.computeIfPresent(log.getOperatedAt().toLocalDate(), (k, v) -> v + 1);
        }

        List<FaceStats.DailyFailure> failureTrend = trend.entrySet().stream()
                .map(e -> new FaceStats.DailyFailure(e.getKey().toString(), e.getValue()))
                .toList();

        List<Long> pendingUserIds = pending.stream().map(FaceReEnroll::getUserId).toList();
        Map<Long, SysUser> userMap = pendingUserIds.isEmpty() ? Map.of()
                : userMapper.selectBatchIds(pendingUserIds).stream()
                        .collect(Collectors.toMap(SysUser::getUserId, u -> u, (a, b) -> a));
        List<FaceStats.PendingReEnroll> pendingList = pending.stream().map(p -> {
            SysUser u = userMap.get(p.getUserId());
            return new FaceStats.PendingReEnroll(p.getUserId(),
                    u == null ? null : u.getUserCode(),
                    u == null ? null : u.getUserName(),
                    p.getReason());
        }).toList();

        return new FaceStats(totalUsers, enrolledUsers, pending.size(), failureTotal, failureTrend, pendingList);
    }

    private boolean isFaceRelated(SysAuditLog log) {
        if ("FACE_PROFILE".equals(log.getObjectType())) return true;
        return "LOGIN".equals(log.getObjectType()) && "FACE_LOGIN".equals(log.getOperationType());
    }

    public record FaceStats(
            long totalUsers,
            long enrolledUsers,
            long pendingReEnroll,
            long recentFailures,
            List<DailyFailure> failureTrend,
            List<PendingReEnroll> pendingList) {
        public record DailyFailure(String date, long count) {}
        public record PendingReEnroll(Long userId, String userCode, String userName, String reason) {}
    }
}
