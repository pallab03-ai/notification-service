package com.pallab.pushnotification.firebase

import android.util.Log
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

class PushMessagingService : FirebaseMessagingService() {

    companion object {
        const val TAG = "PushMessagingService"
        var onNotificationReceived: (() -> Unit)? = null
    }

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        Log.d(TAG, "New token received")
        FirebaseManager.onTokenRefreshed(token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        Log.d(TAG, "Message from: ${message.from}")

        val title = message.notification?.title
            ?: message.data["title"]
            ?: "Push Notification"

        val body = message.notification?.body
            ?: message.data["message"]
            ?: "You have a new notification"

        val notificationId = message.messageId?.hashCode() ?: System.currentTimeMillis().toInt()

        NotificationHelper.showNotification(this, title, body, notificationId)
        onNotificationReceived?.invoke()
    }
}
