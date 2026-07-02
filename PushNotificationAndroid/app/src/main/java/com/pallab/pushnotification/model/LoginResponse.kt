package com.pallab.pushnotification.model

data class LoginResponse(
    val user: UserResponse,
    val access_token: String,
    val refresh_token: String,
    val token_type: String
)
