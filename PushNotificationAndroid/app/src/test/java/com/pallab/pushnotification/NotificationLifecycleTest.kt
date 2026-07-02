package com.pallab.pushnotification

import com.google.gson.Gson
import com.pallab.pushnotification.model.NotificationListResponse
import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationLifecycleTest {

    private val gson = Gson()

    @Test
    fun parseMultipleNotifications() {
        val json = """
            {
                "notifications": [
                    {"id": "n1", "user_id": "u1", "title": "First", "body": "Hello",
                     "notification_type": "system", "priority": "normal",
                     "status": "completed", "created_at": "2026-01-01T00:00:00Z",
                     "updated_at": "2026-01-01T00:00:00Z"},
                    {"id": "n2", "user_id": "u1", "title": "Second", "body": "World",
                     "notification_type": "transactional", "priority": "high",
                     "status": "pending", "created_at": "2026-01-02T00:00:00Z",
                     "updated_at": "2026-01-02T00:00:00Z"}
                ],
                "count": 2
            }
        """.trimIndent()

        val list = gson.fromJson(json, NotificationListResponse::class.java)
        assertEquals(2, list.count)
        assertEquals(2, list.notifications.size)
        assertEquals("First", list.notifications[0].title)
        assertEquals("Second", list.notifications[1].title)
        assertEquals("completed", list.notifications[0].status)
        assertEquals("pending", list.notifications[1].status)
    }

    @Test
    fun allNotificationStatusValues() {
        val statuses = listOf("pending", "queued", "processing", "completed", "failed", "cancelled")
        for (status in statuses) {
            val notif = NotificationResponse(
                id = "n-${status}", title = status, status = status
            )
            assertEquals(status, notif.status)
        }
    }

    @Test
    fun notificationId_isUnique() {
        val n1 = NotificationResponse(id = "uuid-1")
        val n2 = NotificationResponse(id = "uuid-2")
        assertTrue(n1.id != n2.id)
    }

    @Test
    fun emptyNotificationsList_hasZeroCount() {
        val json = """{"notifications": [], "count": 0}"""
        val list = gson.fromJson(json, NotificationListResponse::class.java)
        assertEquals(0, list.count)
        assertTrue(list.notifications.isEmpty())
    }
}
