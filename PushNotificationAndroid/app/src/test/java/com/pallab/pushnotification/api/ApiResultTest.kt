package com.pallab.pushnotification.api

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ApiResultTest {

    @Test
    fun loading_isSingleton() {
        assertEquals(ApiResult.Loading, ApiResult.Loading)
    }

    @Test
    fun success_holdsData() {
        val result = ApiResult.Success("test data")
        assertEquals("test data", result.data)
    }

    @Test
    fun error_holdsCodeAndMessage() {
        val result = ApiResult.Error(404, "Not Found")
        assertEquals(404, result.code)
        assertEquals("Not Found", result.message)
    }

    @Test
    fun networkError_holdsThrowable() {
        val exception = Exception("No internet")
        val result = ApiResult.NetworkError(exception)
        assertEquals("No internet", result.throwable.message)
    }

    @Test
    fun success_isCorrectType() {
        val result = ApiResult.Success(42)
        assertTrue(result is ApiResult<Int>)
        assertTrue(result.data is Int)
    }
}
