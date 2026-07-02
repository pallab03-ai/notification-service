package com.pallab.pushnotification

import android.app.Application
import com.pallab.pushnotification.firebase.NotificationHelper

class PushNotificationApp : Application() {
    override fun onCreate() {
        super.onCreate()
        NotificationHelper.createNotificationChannel(this)
    }
}
