package com.pallab.pushnotification.firebase

import android.util.Log
import com.google.firebase.messaging.FirebaseMessaging
import com.pallab.pushnotification.api.ApiClient
import com.pallab.pushnotification.model.DeviceRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

object FirebaseManager {

    private const val TAG = "FirebaseManager"
    private var currentToken: String? = null
    var isTokenRegistered: Boolean = false
        internal set
    var authHeader: String = ""

    fun isInitialized(): Boolean {
        return try {
            FirebaseMessaging.getInstance()
            true
        } catch (e: Exception) {
            Log.e(TAG, "Firebase not initialized", e)
            false
        }
    }

    suspend fun getToken(): String? {
        return try {
            val token = FirebaseMessaging.getInstance().token.await()
            currentToken = token
            Log.d(TAG, "FCM token: $token")
            token
        } catch (e: Exception) {
            Log.e(TAG, "Failed to get FCM token: ${e.message}", e)
            null
        }
    }

    fun onTokenRefreshed(token: String) {
        currentToken = token
        Log.d(TAG, "Token refreshed")
        if (authHeader.isNotEmpty()) {
            registerTokenWithBackend(token)
        }
    }

    fun registerTokenWithBackend(token: String) {
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val request = DeviceRequest(token = token)
                val response = ApiClient.getService().registerDevice(authHeader, request)
                if (response.isSuccessful() || response.code() == 409) {
                    isTokenRegistered = true
                    Log.d(TAG, "Token registered with backend")
                } else {
                    isTokenRegistered = false
                    Log.e(TAG, "Backend rejected token: ${response.code()}")
                }
            } catch (e: Exception) {
                isTokenRegistered = false
                Log.e(TAG, "Failed to register token", e)
            }
        }
    }

    suspend fun registerTokenDebug(token: String): String {
        if (authHeader.length < 10) return "NO AUTH"
        return try {
            val request = DeviceRequest(token = token)
            val response = ApiClient.getService().registerDevice(authHeader, request)
            if (response.isSuccessful() || response.code() == 409) {
                isTokenRegistered = true
                "YES"
            } else {
                isTokenRegistered = false
                val body = response.errorBody()?.string() ?: ""
                "HTTP${response.code()}"
            }
        } catch (e: Exception) {
            isTokenRegistered = false
            "NetErr"
        }
    }

    suspend fun registerToken(token: String): Boolean {
        return try {
            val request = DeviceRequest(token = token)
            Log.d(TAG, "Registering device token, authHeader=${if (authHeader.isNotEmpty()) "present" else "MISSING"}")
            Log.d(TAG, "Request body: {\"device_token\":\"${token.take(10)}...\",\"platform\":\"android\"}")
            val response = ApiClient.getService().registerDevice(authHeader, request)
            Log.d(TAG, "Device register response: code=${response.code()}, success=${response.isSuccessful()}")
            if (response.isSuccessful() || response.code() == 409) {
                isTokenRegistered = true
                Log.d(TAG, "Token registered with backend")
                true
            } else {
                isTokenRegistered = false
                val errorBody = response.errorBody()?.string()
                Log.e(TAG, "Backend rejected token: code=${response.code()}, body=$errorBody")
                false
            }
        } catch (e: Exception) {
            isTokenRegistered = false
            Log.e(TAG, "Failed to register token: ${e.message}", e)
            false
        }
    }
}
