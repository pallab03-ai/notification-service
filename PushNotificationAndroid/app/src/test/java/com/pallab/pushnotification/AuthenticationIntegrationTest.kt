package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.LogoutRequest
import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AuthenticationIntegrationTest {

    private val gson = Gson()

    @Test
    fun loginResponse_withNullFullName() {
        val json = """
            {
                "success": true,
                "message": "Login successful.",
                "data": {
                    "user": {"id": "u1", "email": "bob@test.com", "full_name": null,
                              "is_active": true, "is_verified": false},
                    "access_token": "tok", "refresh_token": "ref", "token_type": "bearer"
                }
            }
        """.trimIndent()

        val response = gson.fromJson(json, ApiResponse::class.java)
        val dataJson = gson.toJson(response.data)
        val loginData = gson.fromJson(dataJson, LoginResponse::class.java)
        assertEquals(null, loginData.user.full_name)
        assertEquals("bob@test.com", loginData.user.email)
    }

    @Test
    fun logoutRequest_serialization() {
        val request = LogoutRequest(token = "jwt-token-123")
        val json = gson.toJson(request)
        assertTrue(json.contains("jwt-token-123"))
        assertTrue(json.contains("token"))
    }

    @Test
    fun loginRequest_withSpecialCharacters() {
        val request = com.pallab.pushnotification.model.LoginRequest(
            email = "user+tag@domain.co.uk",
            password = "P@ssw0rd!2024"
        )
        assertEquals("user+tag@domain.co.uk", request.email)
        assertEquals("P@ssw0rd!2024", request.password)
    }

    @Test
    fun userResponse_serialization() {
        val user = UserResponse(
            id = "uuid-123",
            email = "user@example.com",
            full_name = "Test User",
            is_active = true,
            is_verified = true
        )
        val json = gson.toJson(user)
        assertTrue(json.contains("uuid-123"))
        assertTrue(json.contains("Test User"))
        assertTrue(json.contains("user@example.com"))
    }
}
