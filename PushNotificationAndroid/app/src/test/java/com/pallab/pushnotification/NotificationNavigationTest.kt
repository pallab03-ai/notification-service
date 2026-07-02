package com.pallab.pushnotification

import com.pallab.pushnotification.firebase.NotificationHelper
import com.pallab.pushnotification.model.NotificationResponse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationNavigationTest {

    @Test
    fun extras_hasCorrectValues() {
        assertTrue(NotificationHelper.EXTRA_OPEN_HISTORY.isNotEmpty())
        assertTrue(NotificationHelper.EXTRA_TITLE.isNotEmpty())
        assertTrue(NotificationHelper.EXTRA_BODY.isNotEmpty())
    }

    @Test
    fun notificationList_isCorrectType() {
        val list = listOf(
            NotificationResponse(id = "1", title = "A"),
            NotificationResponse(id = "2", title = "B")
        )
        assertEquals(2, list.size)
        assertNotNull(list[0])
    }

    @Test
    fun notificationDefaults() {
        val notif = NotificationResponse()
        assertEquals("", notif.title)
        assertEquals("", notif.body)
    }
}
