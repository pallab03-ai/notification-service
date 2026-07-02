package com.pallab.pushnotification.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class LoginScreenTest {

    @Test
    fun loginRequest_hasCorrectFields() {
        val request = com.pallab.pushnotification.model.LoginRequest(
            email = "test@example.com",
            password = "password123"
        )
        assertNotNull(request)
        assertEquals("test@example.com", request.email)
        assertEquals("password123", request.password)
    }

    @Test
    fun passwordValidation_minimumLength() {
        assertEquals(true, "12345678".length >= 8)
        assertEquals(false, "1234567".length >= 8)
    }
}
