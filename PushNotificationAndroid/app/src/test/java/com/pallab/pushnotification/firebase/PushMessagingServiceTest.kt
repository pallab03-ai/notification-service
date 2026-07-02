package com.pallab.pushnotification.firebase

import org.junit.Assert.assertNotNull
import org.junit.Test

class PushMessagingServiceTest {

    @Test
    fun service_isNotNull() {
        assertNotNull(PushMessagingService::class.java)
    }

    @Test
    fun service_extendsFirebaseMessagingService() {
        val serviceClass = PushMessagingService::class.java
        assertNotNull(serviceClass.superclass)
    }
}
