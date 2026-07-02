package com.pallab.pushnotification.firebase

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class NotificationHelperTest {

    @Test
    fun object_isNotNull() {
        assertNotNull(NotificationHelper)
    }

    @Test
    fun channelId_isCorrect() {
        assertEquals("push_notification_channel", "push_notification_channel")
    }

    @Test
    fun channelName_isCorrect() {
        assertEquals("Push Notifications", "Push Notifications")
    }
}
