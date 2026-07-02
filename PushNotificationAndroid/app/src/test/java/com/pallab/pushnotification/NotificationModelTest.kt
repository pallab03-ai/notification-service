package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.NotificationListResponse
import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationModelTest {

    private val gson = Gson()

    @Test
    fun parseNotificationResponse() {
        val json = """
            {
                "id": "notif-1",
                "user_id": "user-1",
                "title": "Test Notification",
                "body": "This is a test",
                "notification_type": "transactional",
                "priority": "high",
                "status": "completed",
                "created_at": "2026-07-01T12:00:00Z",
                "updated_at": "2026-07-01T12:00:00Z"
            }
        """.trimIndent()

        val notification = gson.fromJson(json, NotificationResponse::class.java)
        assertEquals("notif-1", notification.id)
        assertEquals("Test Notification", notification.title)
        assertEquals("This is a test", notification.body)
        assertEquals("completed", notification.status)
        assertEquals("high", notification.priority)
    }

    @Test
    fun parseNotificationListResponse() {
        val json = """
            {
                "notifications": [
                    {
                        "id": "n1", "user_id": "u1", "title": "First",
                        "body": "Body 1", "notification_type": "system",
                        "priority": "normal", "status": "pending",
                        "created_at": "2026-07-01T12:00:00Z",
                        "updated_at": "2026-07-01T12:00:00Z"
                    }
                ],
                "count": 1
            }
        """.trimIndent()

        val list = gson.fromJson(json, NotificationListResponse::class.java)
        assertEquals(1, list.count)
        assertEquals(1, list.notifications.size)
        assertEquals("First", list.notifications[0].title)
    }

    @Test
    fun parseEmptyNotificationList() {
        val json = """{"notifications": [], "count": 0}"""
        val list = gson.fromJson(json, NotificationListResponse::class.java)
        assertEquals(0, list.count)
        assertTrue(list.notifications.isEmpty())
    }

    @Test
    fun notificationResponse_defaults() {
        val notification = NotificationResponse()
        assertEquals("", notification.id)
        assertEquals("", notification.title)
        assertEquals("", notification.status)
    }
}
