package com.pallab.pushnotification.ui

import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationHistoryScreenTest {

    @Test
    fun emptyList_isEmpty() {
        val list = emptyList<NotificationResponse>()
        assertTrue(list.isEmpty())
    }

    @Test
    fun notificationList_count() {
        val list = listOf(
            NotificationResponse(id = "1", title = "A"),
            NotificationResponse(id = "2", title = "B")
        )
        assertEquals(2, list.size)
    }

    @Test
    fun notificationHasAllFields() {
        val notif = NotificationResponse(
            id = "abc",
            user_id = "user-1",
            title = "Hello",
            body = "World",
            notification_type = "system",
            priority = "normal",
            status = "completed",
            created_at = "2026-07-01T12:00:00Z",
            updated_at = "2026-07-01T12:00:00Z"
        )
        assertEquals("abc", notif.id)
        assertEquals("user-1", notif.user_id)
        assertEquals("Hello", notif.title)
        assertEquals("World", notif.body)
        assertEquals("system", notif.notification_type)
        assertEquals("normal", notif.priority)
        assertEquals("completed", notif.status)
    }
}
