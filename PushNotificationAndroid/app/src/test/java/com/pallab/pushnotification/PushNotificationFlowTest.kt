package com.pallab.pushnotification

import com.pallab.pushnotification.firebase.NotificationHelper
import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PushNotificationFlowTest {

    @Test
    fun notificationHelper_extrasDefined() {
        assertEquals("open_notification_history", NotificationHelper.EXTRA_OPEN_HISTORY)
        assertEquals("notification_title", NotificationHelper.EXTRA_TITLE)
        assertEquals("notification_body", NotificationHelper.EXTRA_BODY)
        assertEquals("notification_id", NotificationHelper.EXTRA_NOTIFICATION_ID)
    }

    @Test
    fun notificationResponse_hasRequiredFields() {
        val notif = NotificationResponse(
            id = "notif-1",
            title = "Test",
            body = "Test body",
            status = "pending"
        )
        assertEquals("notif-1", notif.id)
        assertEquals("Test", notif.title)
        assertEquals("Test body", notif.body)
        assertEquals("pending", notif.status)
    }

    @Test
    fun notificationResponse_allStatuses() {
        val statuses = listOf("pending", "completed", "failed", "cancelled", "processing", "queued")
        for (status in statuses) {
            val notif = NotificationResponse(status = status)
            assertEquals(status, notif.status)
        }
    }
}
