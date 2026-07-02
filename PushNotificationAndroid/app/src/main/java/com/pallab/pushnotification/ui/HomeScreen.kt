package com.pallab.pushnotification.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Badge
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.pallab.pushnotification.api.ApiClient
import com.pallab.pushnotification.firebase.FirebaseManager
import com.pallab.pushnotification.model.UserResponse
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch

@Composable
fun HomeScreen(
    modifier: Modifier = Modifier,
    user: UserResponse? = null,
    authHeader: String = "",
    hasNewNotifications: Boolean = false,
    onLogout: () -> Unit = {},
    onViewNotifications: () -> Unit = {},
    onSessionExpired: () -> Unit = {}
) {
    var backendStatus by remember { mutableStateOf("CHECKING...") }
    var firebaseStatus by remember { mutableStateOf("CHECKING...") }
    var tokenRegistered by remember { mutableStateOf("CHECKING...") }

    LaunchedEffect(Unit) {
        coroutineScope {
            launch { backendStatus = checkBackendHealth() }
            launch { firebaseStatus = checkFirebaseStatus() }
            launch { tokenRegistered = registerTokenWithRetry(authHeader) { onSessionExpired() } }
        }
    }

    Box(
        modifier = modifier.fillMaxSize().padding(24.dp),
        contentAlignment = Alignment.Center
    ) {
        Card(
            modifier = Modifier.fillMaxWidth(),
            elevation = CardDefaults.cardElevation(defaultElevation = 4.dp)
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(PaddingValues(24.dp)),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Text(
                    text = "Push Notification System",
                    fontSize = 22.sp,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.primary
                )

                if (user != null) {
                    Spacer(modifier = Modifier.height(16.dp))
                    Text(
                        text = user.full_name ?: user.email,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.SemiBold
                    )
                    Text(
                        text = user.email,
                        fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }

                Spacer(modifier = Modifier.height(24.dp))
                StatusRow(label = "Backend", value = backendStatus)
                StatusRow(label = "Firebase", value = firebaseStatus)
                StatusRow(label = "Token Registered", value = tokenRegistered)
                Spacer(modifier = Modifier.height(20.dp))

                Button(
                    onClick = onViewNotifications,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("View Notifications")
                        if (hasNewNotifications) {
                            Spacer(modifier = Modifier.width(8.dp))
                            Badge { Text("NEW") }
                        }
                    }
                }

                Spacer(modifier = Modifier.height(8.dp))

                Button(
                    onClick = onLogout,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.error
                    ),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text("Logout")
                }
            }
        }
    }
}

@Composable
private fun StatusRow(label: String, value: String) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 8.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Text(
            text = label,
            fontSize = 14.sp,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        Text(
            text = value,
            fontSize = 16.sp,
            fontWeight = FontWeight.SemiBold
        )
    }
}

private suspend fun registerTokenWithRetry(authHeader: String, onExpired: () -> Unit): String {
    try {
        val token = FirebaseManager.getToken()
        if (token == null) return "NoToken"
        if (authHeader.length < 20) return "BadAuth"
        val request = com.pallab.pushnotification.model.DeviceRequest(token = token)
        val response = ApiClient.getService().registerDevice(authHeader, request)
        return if (response.isSuccessful() || response.code() == 409) {
            FirebaseManager.isTokenRegistered = true
            "YES"
        } else {
            if (response.code() == 401 || response.code() == 403) onExpired()
            "${response.code()}"
        }
    } catch (e: Exception) {
        return "NetErr"
    }
}

private suspend fun checkBackendHealth(): String {
    return try {
        val response = ApiClient.getService().healthLive()
        if (response.isSuccessful()) "CONNECTED" else "OFFLINE"
    } catch (e: Exception) {
        "OFFLINE"
    }
}

private suspend fun checkFirebaseStatus(): String {
    return if (FirebaseManager.isInitialized()) "CONNECTED" else "NOT CONNECTED"
}

@Preview(showBackground = true)
@Composable
private fun HomeScreenPreview() {
    PushNotificationTheme {
        HomeScreen(
            user = UserResponse(
                id = "1",
                email = "alice@example.com",
                full_name = "Alice"
            ),
            hasNewNotifications = true
        )
    }
}
