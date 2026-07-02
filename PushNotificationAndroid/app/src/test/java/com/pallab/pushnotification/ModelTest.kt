package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.DeviceRequest
import com.pallab.pushnotification.model.LoginRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelTest {

    private val gson = Gson()

    @Test
    fun apiResponse_parsesMessage() {
        val json = "{\"message\":\"Operation successful\"}"
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertNotNull(response)
        assertEquals("Operation successful", response.message)
    }

    @Test
    fun loginRequest_serializesCorrectly() {
        val request = LoginRequest("admin", "password123")
        val json = gson.toJson(request)
        assertTrue(json.contains("admin"))
        assertTrue(json.contains("password123"))
    }

    @Test
    fun deviceRequest_serializesCorrectly() {
        val request = DeviceRequest("fcm_token_123")
        val json = gson.toJson(request)
        assertTrue(json.contains("device_token"))
        assertTrue(json.contains("fcm_token_123"))
        assertTrue(json.contains("android"))
    }

    @Test
    fun deviceRequest_defaultsToAndroidPlatform() {
        val request = DeviceRequest("token")
        assertEquals("android", request.platform)
    }
}
