package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.UserResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionPersistenceTest {

    private val gson = Gson()

    @Test
    fun userResponse_serializationRoundTrip() {
        val user = UserResponse(
            id = "user-id",
            email = "alice@example.com",
            full_name = "Alice",
            is_active = true,
            is_verified = false
        )
        val json = gson.toJson(user)
        val parsed = gson.fromJson(json, UserResponse::class.java)
        assertEquals(user.id, parsed.id)
        assertEquals(user.email, parsed.email)
        assertEquals(user.full_name, parsed.full_name)
    }

    @Test
    fun loginResponse_tokensAreDistinct() {
        val loginJson = """
            {
                "user": {"id": "u1", "email": "test@test.com"},
                "access_token": "access-123",
                "refresh_token": "refresh-456",
                "token_type": "bearer"
            }
        """.trimIndent()

        val loginData = gson.fromJson(loginJson, LoginResponse::class.java)
        assertTrue(loginData.access_token != loginData.refresh_token)
        assertEquals("bearer", loginData.token_type)
    }

    @Test
    fun userResponse_inactiveAccount() {
        val user = UserResponse(is_active = false)
        assertEquals(false, user.is_active)
    }

    @Test
    fun userResponse_verifiedAccount() {
        val user = UserResponse(is_verified = true)
        assertEquals(true, user.is_verified)
    }
}
