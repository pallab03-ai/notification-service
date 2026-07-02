package com.pallab.pushnotification.model

data class NotificationResponse(
    val id: String = "",
    val user_id: String = "",
    val title: String = "",
    val body: String = "",
    val notification_type: String = "",
    val priority: String = "",
    val status: String = "",
    val created_at: String = "",
    val updated_at: String = ""
)
