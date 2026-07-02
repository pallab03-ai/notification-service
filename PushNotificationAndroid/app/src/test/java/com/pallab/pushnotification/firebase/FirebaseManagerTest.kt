package com.pallab.pushnotification.firebase

import com.pallab.pushnotification.api.ApiClient
import com.pallab.pushnotification.model.DeviceRequest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class FirebaseManagerTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun object_isNotNull() {
        assertNotNull(FirebaseManager)
    }

    @Test
    fun tokenRegistered_startsFalse() {
        assertFalse(FirebaseManager.isTokenRegistered)
    }

    @Test
    fun deviceRequest_hasAndroidPlatform() {
        val request = DeviceRequest("test_token")
        assertEquals("android", request.platform)
    }

    @Test
    fun deviceRequest_storesToken() {
        val request = DeviceRequest("fcm_token_abc123")
        assertEquals("fcm_token_abc123", request.token)
    }
}
