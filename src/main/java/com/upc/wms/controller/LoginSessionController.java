package com.upc.wms.controller;

import com.upc.wms.common.Result;
import com.upc.wms.filter.JwtAuthenticationFilter;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import io.jsonwebtoken.Claims;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequiredArgsConstructor
public class LoginSessionController {
    private final LoginSessionStore sessions;

    @PostMapping("/user/logout")
    public Result<Void> logout(
            @RequestAttribute(JwtAuthenticationFilter.SESSION_FINGERPRINT) String fingerprint,
            @RequestAttribute(JwtAuthenticationFilter.SESSION_CLAIMS) Claims claims) {
        sessions.revoke(fingerprint, JwtUtil.isFaceSession(claims), claims.getExpiration().toInstant());
        return Result.success();
    }
}
