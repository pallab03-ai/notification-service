package com.pallab.pushnotification.api

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Before
import org.junit.Test

class ApiServiceTest {

    private lateinit var server: MockWebServer
    private lateinit var service: ApiService

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        val baseUrl = server.url("/").toString()
        service = ApiClient.createService(baseUrl)
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun service_isCreated() {
        assertNotNull(service)
    }

    @Test
    fun healthLive_returnsSuccessfulResponse() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("{\"status\":\"UP\"}")
        )

        val response = service.healthLive()

        assertEquals(true, response.isSuccessful())
        assertEquals("UP", response.body()?.status)
    }

    @Test
    fun healthReady_returnsSuccessfulResponse() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("{\"status\":\"UP\"}")
        )

        val response = service.healthReady()

        assertEquals(true, response.isSuccessful())
        assertEquals("UP", response.body()?.status)
    }
}
