package com.upc.wms.service.face;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.upc.wms.entity.FaceReEnroll;
import com.upc.wms.mapper.FaceReEnrollMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;

/**
 * 人脸重录要求服务。
 * <p>
 * 管理员发起「要求本人重新录入」后写入一条 PENDING 要求；被要求用户重录成功后
 * 解除（标记 DONE）。每个账号同一时刻最多一条生效要求（upsert 语义）。
 */
@Service
@RequiredArgsConstructor
public class FaceReEnrollService {

    public static final String STATUS_PENDING = "PENDING";
    public static final String STATUS_DONE = "DONE";

    private final FaceReEnrollMapper mapper;

    /** 管理员发起或更新重录要求（覆盖旧原因，重置为待重录）。 */
    public void require(Long userId, String reason) {
        FaceReEnroll existing = current(userId);
        if (existing == null) {
            FaceReEnroll entry = new FaceReEnroll();
            entry.setUserId(userId);
            entry.setReason(reason);
            entry.setStatus(STATUS_PENDING);
            mapper.insert(entry);
        } else {
            existing.setReason(reason);
            existing.setStatus(STATUS_PENDING);
            mapper.updateById(existing);
        }
    }

    /** 查询账号当前待处理的重录要求；无要求返回 null。 */
    public FaceReEnroll current(Long userId) {
        return mapper.selectOne(new LambdaQueryWrapper<FaceReEnroll>()
                .eq(FaceReEnroll::getUserId, userId)
                .eq(FaceReEnroll::getStatus, STATUS_PENDING));
    }

    /** 用户重录成功后解除要求（标记 DONE）。 */
    public void clear(Long userId) {
        FaceReEnroll existing = current(userId);
        if (existing != null) {
            existing.setStatus(STATUS_DONE);
            existing.setUpdatedAt(LocalDateTime.now());
            mapper.updateById(existing);
        }
    }
}
