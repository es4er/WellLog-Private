package com.upc.wms.service.face;

import com.upc.wms.entity.FaceConsent;
import com.upc.wms.mapper.FaceConsentMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import java.time.LocalDateTime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class FaceConsentServiceTest {

    private FaceConsentMapper mapper;
    private FaceConsentService service;

    @BeforeEach
    void setUp() {
        mapper = mock(FaceConsentMapper.class);
        service = new FaceConsentService(mapper);
    }

    @Test
    void recordConsent_firstTime_insertsWithVersionPurposeAndTime() {
        when(mapper.selectOne(any())).thenReturn(null);

        service.recordConsent(9001L);

        ArgumentCaptor<FaceConsent> captor = ArgumentCaptor.forClass(FaceConsent.class);
        verify(mapper).insert((FaceConsent) captor.capture());
        FaceConsent consent = captor.getValue();
        assertThat(consent.getUserId()).isEqualTo(9001L);
        assertThat(consent.getConsentVersion()).isEqualTo(FaceConsentService.CONSENT_VERSION);
        assertThat(consent.getPurpose()).isEqualTo(FaceConsentService.PURPOSE);
        assertThat(consent.getConsentedAt()).isNotNull();
        assertThat(consent.getRevokedAt()).isNull();
    }

    @Test
    void recordConsent_existing_updatesAndClearsRevokedAt() {
        FaceConsent existing = new FaceConsent();
        existing.setConsentId(1L);
        existing.setUserId(9001L);
        existing.setRevokedAt(LocalDateTime.now());
        when(mapper.selectOne(any())).thenReturn(existing);

        service.recordConsent(9001L);

        verify(mapper, never()).insert(any(FaceConsent.class));
        verify(mapper).update(any(), any());
    }

    @Test
    void revokeConsent_setsRevokedAtWhenCurrentlyActive() {
        FaceConsent existing = new FaceConsent();
        existing.setConsentId(1L);
        existing.setUserId(9001L);
        when(mapper.selectOne(any())).thenReturn(existing);

        service.revokeConsent(9001L);

        verify(mapper).updateById((FaceConsent) existing);
        assertThat(existing.getRevokedAt()).isNotNull();
    }

    @Test
    void revokeConsent_alreadyRevoked_isNoop() {
        FaceConsent existing = new FaceConsent();
        existing.setConsentId(1L);
        existing.setUserId(9001L);
        existing.setRevokedAt(LocalDateTime.now());
        when(mapper.selectOne(any())).thenReturn(existing);

        service.revokeConsent(9001L);

        verify(mapper, never()).updateById(any(FaceConsent.class));
    }
}
