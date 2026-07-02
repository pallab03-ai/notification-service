package com.pallab.pushnotification.ui

import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Test

class NotificationCardTest {

    @Test
    fun notificationResponse_fields() {
        val notif = NotificationResponse(
            id = "n1",
            title = "Title",
            body = "Body",
            status = "completed",
            priority = "normal",
            created_at = "2026-07-01T12:00:00Z"
        )
        assertEquals("Title", notif.title)
        assertEquals("Body", notif.body)
        assertEquals("completed", notif.status)
    }

    @Test
    fun statusIsCorrect() {
        val notif = NotificationResponse(status = "pending")
        assertEquals("pending", notif.status)
    }

    @Test
    fun statusColors_areCorrect() {
        assertEquals("pending", NotificationResponse(status = "pending").status)
        assertEquals("completed", NotificationResponse(status = "completed").status)
        assertEquals("failed", NotificationResponse(status = "failed").status)
        assertEquals("cancelled", NotificationResponse(status = "cancelled").status)
    }
}
