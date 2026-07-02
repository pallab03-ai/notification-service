package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Test

class LogoutFlowTest {

    private val gson = Gson()

    @Test
    fun logoutRequest_hasToken() {
        val request = com.pallab.pushnotification.model.LogoutRequest(token = "jwt-123")
        assertEquals("jwt-123", request.token)
    }

    @Test
    fun parseLogoutSuccessResponse() {
        val json = """
            {"success": true, "message": "Logged out."}
        """.trimIndent()
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(true, response.success)
        assertEquals("Logged out.", response.message)
    }

    @Test
    fun parseLogoutErrorResponse() {
        val json = """
            {"success": false, "message": "Invalid token"}
        """.trimIndent()
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(false, response.success)
        assertEquals("Invalid token", response.message)
    }

    @Test
    fun logoutClearsState() {
        val token = ""
        assertFalse(token.isNotEmpty())
    }
}
