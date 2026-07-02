package com.pallab.pushnotification.model

data class UserResponse(
    val id: String = "",
    val email: String = "",
    val full_name: String? = null,
    val is_active: Boolean = true,
    val is_verified: Boolean = false
)
