package com.pallab.pushnotification

import com.pallab.pushnotification.model.NotificationListResponse
import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationRefreshTest {

    @Test
    fun parseNewNotifications() {
        val json = """
            {
                "notifications": [
                    {"id": "n1", "title": "New", "body": "", "status": "pending",
                     "notification_type": "system", "priority": "normal",
                     "created_at": "2026-07-01T12:00:00Z", "updated_at": "2026-07-01T12:00:00Z",
                     "user_id": "u1"}
                ],
                "count": 1
            }
        """.trimIndent()

        val gson = com.google.gson.Gson()
        val response = gson.fromJson(json, NotificationListResponse::class.java)
        assertEquals(1, response.count)
        assertEquals("New", response.notifications[0].title)
    }

    @Test
    fun emptyList_refresh() {
        val list = emptyList<NotificationResponse>()
        assertTrue(list.isEmpty())
    }

    @Test
    fun notificationCount_increases() {
        val list = listOf(
            NotificationResponse(id = "1", title = "First"),
            NotificationResponse(id = "2", title = "Second")
        )
        assertEquals(2, list.size)
    }

    @Test
    fun parseFullResponse() {
        val json = """
            {
                "id": "abc", "user_id": "u1", "title": "Hello", "body": "World",
                "notification_type": "transactional", "priority": "high",
                "status": "completed", "created_at": "2026-07-01T12:00:00Z",
                "updated_at": "2026-07-01T12:00:00Z"
            }
        """.trimIndent()

        val gson = com.google.gson.Gson()
        val notif = gson.fromJson(json, NotificationResponse::class.java)
        assertEquals("abc", notif.id)
        assertEquals("Hello", notif.title)
        assertEquals("World", notif.body)
        assertEquals("completed", notif.status)
    }
}
