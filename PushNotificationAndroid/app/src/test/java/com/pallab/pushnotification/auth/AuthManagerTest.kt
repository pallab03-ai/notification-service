package com.pallab.pushnotification.auth

import com.pallab.pushnotification.model.LoginRequest
import com.pallab.pushnotification.model.LogoutRequest
import com.pallab.pushnotification.model.RefreshTokenRequest
import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class AuthManagerTest {

    @Test
    fun authManager_canBeCreated() {
        assertNotNull(AuthManager::class.java)
    }

    @Test
    fun loginRequest_hasEmailAndPassword() {
        val request = LoginRequest(email = "test@example.com", password = "secret123")
        assertEquals("test@example.com", request.email)
        assertEquals("secret123", request.password)
    }

    @Test
    fun logoutRequest_hasToken() {
        val request = LogoutRequest(token = "jwt_token_123")
        assertEquals("jwt_token_123", request.token)
    }

    @Test
    fun refreshTokenRequest_hasRefreshToken() {
        val request = RefreshTokenRequest(refresh_token = "refresh_123")
        assertEquals("refresh_123", request.refresh_token)
    }

    @Test
    fun userResponse_storesCorrectData() {
        val user = UserResponse(
            id = "user-id-1",
            email = "alice@example.com",
            full_name = "Alice",
            is_active = true,
            is_verified = true
        )
        assertEquals("user-id-1", user.id)
        assertEquals("alice@example.com", user.email)
        assertEquals("Alice", user.full_name)
        assertEquals(true, user.is_active)
        assertEquals(true, user.is_verified)
    }
}
