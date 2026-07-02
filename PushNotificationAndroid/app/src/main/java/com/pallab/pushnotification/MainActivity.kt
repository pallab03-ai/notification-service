package com.pallab.pushnotification

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import com.pallab.pushnotification.auth.AuthManager
import com.pallab.pushnotification.firebase.NotificationHelper
import com.pallab.pushnotification.model.UserResponse
import com.pallab.pushnotification.ui.HomeScreen
import com.pallab.pushnotification.ui.LoadingScreen
import com.pallab.pushnotification.ui.LoginScreen
import com.pallab.pushnotification.ui.NotificationHistoryScreen
import com.pallab.pushnotification.ui.PushNotificationTheme
import com.pallab.pushnotification.ui.RegisterScreen
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    internal lateinit var authManager: AuthManager
    internal var navigateToHistory = false
    private val requestPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ -> }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        authManager = AuthManager(this)
        enableEdgeToEdge()
        requestNotificationPermission()
        handleNotificationIntent(intent)
        setContent {
            App()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleNotificationIntent(intent)
    }

    private fun handleNotificationIntent(intent: Intent?) {
        val extras = intent?.extras ?: return
        if (extras.getBoolean(NotificationHelper.EXTRA_OPEN_HISTORY, false)) {
            navigateToHistory = true
        }
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(
                    this,
                    Manifest.permission.POST_NOTIFICATIONS
                ) != PackageManager.PERMISSION_GRANTED
            ) {
                requestPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }
}

private enum class Screen { Loading, Login, Register, Home, NotificationHistory }

@Composable
private fun App(
    activity: MainActivity,
    authManager: AuthManager
) {
    var currentScreen by remember { mutableStateOf(Screen.Loading) }
    var currentUser by remember { mutableStateOf<UserResponse?>(null) }
    var previousScreen by remember { mutableStateOf(Screen.Home) }
    var hasNewNotification by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        val hasSession = authManager.restoreSession()
        if (hasSession) {
            currentUser = authManager.currentUser
            if (activity.navigateToHistory) {
                currentScreen = Screen.NotificationHistory
                activity.navigateToHistory = false
            } else {
                currentScreen = Screen.Home
            }
        } else {
            currentScreen = Screen.Login
        }
    }

    LaunchedEffect(activity.navigateToHistory) {
        if (activity.navigateToHistory) {
            hasNewNotification = true
            currentScreen = Screen.NotificationHistory
            activity.navigateToHistory = false
        }
    }

    PushNotificationTheme {
        Scaffold { padding ->
            when (currentScreen) {
                Screen.Loading -> {
                    LoadingScreen(modifier = Modifier.padding(padding))
                }
                Screen.Login -> {
                    LoginScreen(
                        modifier = Modifier.padding(padding),
                        authManager = authManager,
                        onLoginSuccess = {
                            currentUser = authManager.currentUser
                            currentScreen = Screen.Home
                        },
                        onNavigateToRegister = {
                            currentScreen = Screen.Register
                        }
                    )
                }
                Screen.Register -> {
                    RegisterScreen(
                        modifier = Modifier.padding(padding),
                        authManager = authManager,
                        onRegisterSuccess = {
                            currentUser = authManager.currentUser
                            currentScreen = Screen.Home
                        },
                        onNavigateToLogin = {
                            currentScreen = Screen.Login
                        }
                    )
                }
                Screen.Home -> {
                    HomeScreen(
                        modifier = Modifier.padding(padding),
                        user = currentUser,
                        authHeader = authManager.getAuthHeader(),
                        hasNewNotifications = hasNewNotification,
                        onViewNotifications = {
                            hasNewNotification = false
                            previousScreen = Screen.Home
                            currentScreen = Screen.NotificationHistory
                        },
                        onLogout = {
                            CoroutineScope(Dispatchers.IO).launch {
                                authManager.logout()
                            }
                            currentUser = null
                            currentScreen = Screen.Login
                        },
                        onSessionExpired = {
                            CoroutineScope(Dispatchers.IO).launch {
                                authManager.logout()
                            }
                            currentUser = null
                            currentScreen = Screen.Login
                        }
                    )
                }
                Screen.NotificationHistory -> {
                    NotificationHistoryScreen(
                        modifier = Modifier.padding(padding),
                        authHeader = authManager.getAuthHeader(),
                        onOpened = { hasNewNotification = false },
                        onBack = {
                            currentScreen = previousScreen
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun App() {
    val context = LocalContext.current
    val activity = context as MainActivity
    val authManager = remember { activity.authManager }
    App(activity = activity, authManager = authManager)
}
