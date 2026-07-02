package com.pallab.pushnotification.auth

import android.content.Context
import com.pallab.pushnotification.api.ApiClient
import com.pallab.pushnotification.firebase.FirebaseManager
import com.pallab.pushnotification.model.ApiResponse
import com.pallab.pushnotification.model.LoginRequest
import com.pallab.pushnotification.model.LoginResponse
import com.pallab.pushnotification.model.LogoutRequest
import com.pallab.pushnotification.model.RegisterRequest
import com.pallab.pushnotification.model.UserResponse

class AuthManager(context: Context) {

    private val sessionManager = SessionManager(context)

    val currentUser: UserResponse?
        get() = sessionManager.getUser()

    val isLoggedIn: Boolean
        get() = sessionManager.hasSession()

    fun getAccessToken(): String? = sessionManager.getAccessToken()

    fun getAuthHeader(): String {
        val token = getAccessToken()
        if (token.isNullOrEmpty()) return ""
        return "Bearer $token"
    }

    suspend fun register(email: String, password: String, fullName: String): Result<UserResponse> {
        return try {
            val request = RegisterRequest(email = email, password = password, full_name = fullName)
            val response = ApiClient.getService().register(request)
            if (response.isSuccessful()) {
                val body = response.body()
                if (body?.success == true && body.data != null) {
                    val loginData = body.data
                    if (loginData.access_token.isEmpty()) {
                        Result.failure(Exception("Empty token"))
                    } else {
                        sessionManager.saveSession(
                            accessToken = loginData.access_token,
                            refreshToken = loginData.refresh_token,
                            user = loginData.user
                        )
                        FirebaseManager.authHeader = getAuthHeader()
                        Result.success(loginData.user)
                    }
                } else {
                    Result.failure(Exception(body?.message ?: "Registration failed"))
                }
            } else {
                val errorBody = response.errorBody()?.string()
                val message = extractErrorMessage(errorBody)
                Result.failure(Exception(message))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun login(email: String, password: String): Result<UserResponse> {
        return try {
            val request = LoginRequest(email = email, password = password)
            val response = ApiClient.getService().login(request)
            if (response.isSuccessful()) {
                val body = response.body()
                if (body?.success == true && body.data != null) {
                    val loginData = body.data
                    sessionManager.saveSession(
                        accessToken = loginData.access_token,
                        refreshToken = loginData.refresh_token,
                        user = loginData.user
                    )
                    FirebaseManager.authHeader = getAuthHeader()
                    Result.success(loginData.user)
                } else {
                    Result.failure(Exception(body?.message ?: "Login failed"))
                }
            } else {
                val errorBody = response.errorBody()?.string()
                val message = extractErrorMessage(errorBody)
                Result.failure(Exception(message))
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun logout() {
        val token = getAccessToken()
        if (token != null) {
            try {
                val authHeader = getAuthHeader()
                val request = LogoutRequest(token = token)
                ApiClient.getService().logout(authHeader, request)
            } catch (_: Exception) {
            }
        }
        sessionManager.clearSession()
        FirebaseManager.authHeader = ""
        FirebaseManager.isTokenRegistered = false
    }

    fun restoreSession(): Boolean {
        return sessionManager.hasSession().also { hasSession ->
            if (hasSession) {
                FirebaseManager.authHeader = getAuthHeader()
            }
        }
    }

    private fun extractErrorMessage(errorBody: String?): String {
        if (errorBody.isNullOrEmpty()) return "Unknown error"
        return try {
            val gson = com.google.gson.Gson()
            val errorResponse = gson.fromJson(errorBody, ApiResponse::class.java)
            errorResponse.message.ifEmpty { "Unknown error" }
        } catch (e: Exception) {
            "Unknown error"
        }
    }
}
