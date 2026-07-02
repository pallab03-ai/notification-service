package com.pallab.pushnotification.model

data class ApiResponse<T>(
    val success: Boolean = true,
    val message: String = "",
    val data: T? = null
)
