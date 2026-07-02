package com.pallab.pushnotification.model

data class NotificationListResponse(
    val notifications: List<NotificationResponse> = emptyList(),
    val count: Int = 0
)
