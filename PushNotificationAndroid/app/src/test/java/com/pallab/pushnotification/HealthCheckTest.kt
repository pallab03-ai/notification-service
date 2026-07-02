package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.HealthResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class HealthCheckTest {

    private val gson = Gson()

    @Test
    fun parseHealthResponse_statusUP() {
        val json = "{\"status\":\"UP\"}"
        val response = gson.fromJson(json, HealthResponse::class.java)
        assertNotNull(response)
        assertEquals("UP", response.status)
    }

    @Test
    fun parseHealthResponse_statusDOWN() {
        val json = "{\"status\":\"DOWN\"}"
        val response = gson.fromJson(json, HealthResponse::class.java)
        assertNotNull(response)
        assertEquals("DOWN", response.status)
    }

    @Test
    fun parseHealthResponse_differentStatus() {
        val json = "{\"status\":\"OUT_OF_SERVICE\"}"
        val response = gson.fromJson(json, HealthResponse::class.java)
        assertNotNull(response)
        assertEquals("OUT_OF_SERVICE", response.status)
    }
}
