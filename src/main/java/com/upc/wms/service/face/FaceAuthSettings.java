package com.upc.wms.service.face;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public record FaceAuthSettings(boolean enabled, String serviceUrl, String serviceKey) {
    public FaceAuthSettings(
            @Value("${WMS_FACE_ENABLED:false}") boolean enabled,
            @Value("${FACE_SERVICE_URL:http://127.0.0.1:8091}") String serviceUrl,
            @Value("${FACE_SERVICE_KEY:}") String serviceKey) {
        this.enabled = enabled;
        this.serviceUrl = serviceUrl;
        this.serviceKey = serviceKey;
    }
}
