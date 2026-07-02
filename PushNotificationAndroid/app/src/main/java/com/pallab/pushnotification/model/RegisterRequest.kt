package com.pallab.pushnotification.model

data class RegisterRequest(
    val email: String,
    val password: String,
    val full_name: String
)
