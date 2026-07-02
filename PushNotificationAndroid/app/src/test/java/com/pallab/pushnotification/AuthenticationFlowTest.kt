package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AuthenticationFlowTest {

    private val gson = Gson()

    @Test
    fun parseLoginResponse_envelope() {
        val json = """
            {
                "success": true,
                "message": "Login successful.",
                "data": {
                    "user": {
                        "id": "abc-123",
                        "email": "test@example.com",
                        "full_name": "Test User",
                        "is_active": true,
                        "is_verified": false
                    },
                    "access_token": "eyJhbGci...",
                    "refresh_token": "eyJhbGci...ref",
                    "token_type": "bearer"
                }
            }
        """.trimIndent()

        val response = gson.fromJson(json, ApiResponse::class.java)
        assertNotNull(response)
        assertEquals(true, response.success)
    }

    @Test
    fun parseLoginResponse_data() {
        val json = """
            {
                "success": true,
                "message": "Login successful.",
                "data": {
                    "user": {
                        "id": "abc-123",
                        "email": "test@example.com",
                        "full_name": "Test User",
                        "is_active": true,
                        "is_verified": false
                    },
                    "access_token": "eyJhbGci...",
                    "refresh_token": "eyJhbGci...ref",
                    "token_type": "bearer"
                }
            }
        """.trimIndent()

        val loginDataJson = gson.toJson(
            gson.fromJson(json, ApiResponse::class.java).data
        )
        val loginData = gson.fromJson(loginDataJson, LoginResponse::class.java)
        assertNotNull(loginData)
        assertEquals("eyJhbGci...", loginData.access_token)
        assertEquals("bearer", loginData.token_type)
    }

    @Test
    fun parseErrorResponse() {
        val json = """
            {"success": false, "message": "Invalid credentials"}
        """.trimIndent()
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(false, response.success)
        assertEquals("Invalid credentials", response.message)
    }

    @Test
    fun validateEmailPattern() {
        val emailPattern = Regex("^[A-Za-z0-9+_.-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$")
        assertTrue(emailPattern.matches("test@example.com"))
        assertTrue(!emailPattern.matches("not-an-email"))
    }
}
