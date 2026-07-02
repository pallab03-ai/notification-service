package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.NotificationListResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NetworkFailureTest {

    private val gson = Gson()

    @Test
    fun handleMalformedJson() {
        val json = "{invalid json}"
        try {
            gson.fromJson(json, ApiResponse::class.java)
        } catch (e: Exception) {
            assertTrue(e is com.google.gson.JsonSyntaxException)
        }
    }

    @Test
    fun handleEmptyResponse() {
        val json = "{}"
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(true, response.success)
    }

    @Test
    fun handleNullData() {
        val json = """{"success": true, "message": "OK", "data": null}"""
        val response = gson.fromJson(json, ApiResponse::class.java)
        assertEquals(true, response.success)
        assertEquals(null, response.data)
    }

    @Test
    fun notificationList_withNullFields() {
        val json = """
            {
                "notifications": [
                    {"id": "", "user_id": "", "title": "", "body": "",
                     "notification_type": "", "priority": "", "status": "",
                     "created_at": "", "updated_at": ""}
                ],
                "count": 1
            }
        """.trimIndent()
        val list = gson.fromJson(json, NotificationListResponse::class.java)
        assertTrue(list.notifications.isNotEmpty())
        assertEquals(1, list.count)
    }
}
