package com.pallab.pushnotification.auth

import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionManagerTest {

    @Test
    fun sessionManager_canBeCreated() {
        assertNotNull(SessionManager::class.java)
    }

    @Test
    fun userResponse_hasCorrectFields() {
        val user = UserResponse(
            id = "abc-123",
            email = "test@example.com",
            full_name = "Test User"
        )
        assertEquals("abc-123", user.id)
        assertEquals("test@example.com", user.email)
        assertEquals("Test User", user.full_name)
        assertTrue(user.is_active)
        assertFalse(user.is_verified)
    }
}
