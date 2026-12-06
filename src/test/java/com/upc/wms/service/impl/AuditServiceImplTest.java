package com.upc.wms.service.impl;

import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.upc.wms.dto.PageResult;
import com.upc.wms.entity.SysAuditLog;
import com.upc.wms.mapper.SysAuditLogMapper;
import com.upc.wms.mapper.SysUserMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class AuditServiceImplTest {

    private SysAuditLogMapper sysAuditLogMapper;
    private SysUserMapper sysUserMapper;
    private AuditServiceImpl service;

    @BeforeEach
    void setUp() {
        sysAuditLogMapper = mock(SysAuditLogMapper.class);
        sysUserMapper = mock(SysUserMapper.class);
        service = new AuditServiceImpl(sysAuditLogMapper, sysUserMapper);
    }

    @Test
    void listFaceAudit_queriesMapperAndReturnsPage() {
        Page<SysAuditLog> page = new Page<>(1, 10);
        page.setRecords(List.of(new SysAuditLog()));
        page.setTotal(1);
        when(sysAuditLogMapper.selectPage(any(), any())).thenReturn(page);

        PageResult<SysAuditLog> result = service.listFaceAudit(1, 10, "FACE_ENROLL", "SUCCESS");

        verify(sysAuditLogMapper).selectPage(any(), any());
        assertThat(result.getTotal()).isEqualTo(1);
        assertThat(result.getRecords()).hasSize(1);
    }

    @Test
    void listLoginAudit_supportsMethodFilter() {
        Page<SysAuditLog> page = new Page<>(1, 10);
        page.setTotal(0);
        when(sysAuditLogMapper.selectPage(any(), any())).thenReturn(page);

        PageResult<SysAuditLog> result = service.listLoginAudit(1, 10, null, null, "FACE_LOGIN");

        verify(sysAuditLogMapper).selectPage(any(), any());
        assertThat(result.getTotal()).isZero();
    }
}
