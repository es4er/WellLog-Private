package com.upc.wms.service.face;

import com.upc.wms.entity.FaceReEnroll;
import com.upc.wms.mapper.FaceReEnrollMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class FaceReEnrollServiceTest {

    private FaceReEnrollMapper mapper;
    private FaceReEnrollService service;

    @BeforeEach
    void setUp() {
        mapper = mock(FaceReEnrollMapper.class);
        service = new FaceReEnrollService(mapper);
    }

    @Test
    void require_firstTime_insertsPendingRequirement() {
        when(mapper.selectOne(any())).thenReturn(null);

        service.require(9001L, "原模板失效，请重新录入");

        ArgumentCaptor<FaceReEnroll> captor = ArgumentCaptor.forClass(FaceReEnroll.class);
        verify(mapper).insert((FaceReEnroll) captor.capture());
        assertThat(captor.getValue().getUserId()).isEqualTo(9001L);
        assertThat(captor.getValue().getReason()).isEqualTo("原模板失效，请重新录入");
        assertThat(captor.getValue().getStatus()).isEqualTo("PENDING");
    }

    @Test
    void require_existing_updatesReasonAndResetsToPending() {
        FaceReEnroll existing = new FaceReEnroll();
        existing.setReEnrollId(1L);
        existing.setUserId(9001L);
        existing.setStatus("DONE");
        when(mapper.selectOne(any())).thenReturn(existing);

        service.require(9001L, "再次要求");

        verify(mapper, never()).insert(any(FaceReEnroll.class));
        verify(mapper).updateById((FaceReEnroll) existing);
        assertThat(existing.getStatus()).isEqualTo("PENDING");
        assertThat(existing.getReason()).isEqualTo("再次要求");
    }

    @Test
    void clear_marksPendingAsDone() {
        FaceReEnroll existing = new FaceReEnroll();
        existing.setReEnrollId(1L);
        existing.setUserId(9001L);
        existing.setStatus("PENDING");
        when(mapper.selectOne(any())).thenReturn(existing);

        service.clear(9001L);

        verify(mapper).updateById((FaceReEnroll) existing);
        assertThat(existing.getStatus()).isEqualTo("DONE");
    }
}
