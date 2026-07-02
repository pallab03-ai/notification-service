package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.LoginRequest
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EndToEndFlowTest {

    private val gson = Gson()

    @Test
    fun parseFullLoginResponse() {
        val json = """
            {
                "success": true,
                "message": "Login successful.",
                "data": {
                    "user": {
                        "id": "u1", "email": "alice@example.com",
                        "full_name": "Alice", "is_active": true, "is_verified": false
                    },
                    "access_token": "jwt-token-here",
                    "refresh_token": "refresh-token-here",
                    "token_type": "bearer"
                }
            }
        """.trimIndent()

        val response = gson.fromJson(json, ApiResponse::class.java)
        assertTrue(response.success)
        assertEquals("Login successful.", response.message)

        val dataJson = gson.toJson(response.data)
        val loginData = gson.fromJson(dataJson, LoginResponse::class.java)
        assertEquals("jwt-token-here", loginData.access_token)
        assertEquals("refresh-token-here", loginData.refresh_token)
        assertEquals("u1", loginData.user.id)
        assertEquals("Alice", loginData.user.full_name)
    }

    @Test
    fun loginRequest_serialization() {
        val request = LoginRequest(email = "test@example.com", password = "secret123")
        val json = gson.toJson(request)
        assertTrue(json.contains("test@example.com"))
        assertTrue(json.contains("secret123"))
        assertTrue(json.contains("email"))
        assertTrue(json.contains("password"))
    }

    @Test
    fun parseErrorResponseFor401() {
        val json = """{"success": false, "message": "Invalid credentials"}"""
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(false, response.success)
        assertEquals("Invalid credentials", response.message)
    }

    @Test
    fun userResponse_defaults() {
        val user = UserResponse()
        assertEquals("", user.id)
        assertEquals("", user.email)
        assertEquals(true, user.is_active)
        assertEquals(false, user.is_verified)
    }

    @Test
    fun parseErrorResponseFor403() {
        val json = """{"success": false, "message": "User is inactive"}"""
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(false, response.success)
        assertEquals("User is inactive", response.message)
    }

    @Test
    fun parseErrorResponseFor500() {
        val json = """{"success": false, "message": "Internal server error"}"""
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(false, response.success)
        assertEquals("Internal server error", response.message)
    }
}
