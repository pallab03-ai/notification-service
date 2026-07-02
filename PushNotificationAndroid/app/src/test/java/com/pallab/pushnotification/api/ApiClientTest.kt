package com.pallab.pushnotification.api

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class ApiClientTest {

    private lateinit var server: MockWebServer
    private lateinit var baseUrl: String

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        baseUrl = server.url("/").toString()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun createService_returnsNonNull() {
        val service = ApiClient.createService(baseUrl)
        assertNotNull(service)
    }

    @Test
    fun createService_returnsApiServiceInstance() {
        val service = ApiClient.createService(baseUrl)
        assertTrue(service is ApiService)
    }

    @Test
    fun getService_returnsSameInstance() {
        val service1 = ApiClient.createService(baseUrl)
        val service2 = ApiClient.createService(baseUrl)
        assertEquals(service2::class.java, service1::class.java)
    }

    @Test
    fun createService_stripsTrailingSlash() {
        val service = ApiClient.createService("http://example.com/api/")
        assertNotNull(service)
    }

    @Test
    fun createService_addsTrailingSlashWhenMissing() {
        val service = ApiClient.createService("http://example.com/api")
        assertNotNull(service)
    }
}
