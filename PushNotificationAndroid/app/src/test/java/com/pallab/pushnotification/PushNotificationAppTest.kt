package com.pallab.pushnotification

import android.app.Application
import org.junit.Assert.assertNotNull
import org.junit.Test

class PushNotificationAppTest {

    @Test
    fun application_canBeInstantiated() {
        val app = PushNotificationApp()
        assertNotNull(app)
    }
}
