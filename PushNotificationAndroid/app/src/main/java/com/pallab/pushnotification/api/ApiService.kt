package com.pallab.pushnotification.api

import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.DeviceRequest
import com.pallab.pushnotification.model.HealthResponse
import com.pallab.pushnotification.model.LoginRequest
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.LogoutRequest
import com.pallab.pushnotification.model.RegisterRequest
import com.pallab.pushnotification.model.NotificationListResponse
import com.pallab.pushnotification.model.NotificationResponse
import com.pallab.pushnotification.model.UserResponse
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.POST

interface ApiService {

    @POST("auth/register")
    suspend fun register(@Body request: RegisterRequest): Response<ApiResponse<LoginResponse>>

    @POST("auth/login")
    suspend fun login(@Body request: LoginRequest): Response<ApiResponse<LoginResponse>>

    @POST("auth/logout")
    suspend fun logout(
        @Header("Authorization") authHeader: String,
        @Body request: LogoutRequest
    ): Response<ApiResponse<Any?>>

    @GET("auth/me")
    suspend fun me(@Header("Authorization") authHeader: String): Response<ApiResponse<UserResponse>>

    @POST("devices")
    suspend fun registerDevice(
        @Header("Authorization") authHeader: String,
        @Body request: DeviceRequest
    ): Response<ApiResponse<Any?>>

    @GET("notifications")
    suspend fun getNotifications(
        @Header("Authorization") authHeader: String
    ): Response<ApiResponse<NotificationListResponse>>

    @GET("health/live")
    suspend fun healthLive(): Response<HealthResponse>

    @GET("health/ready")
    suspend fun healthReady(): Response<HealthResponse>
}
