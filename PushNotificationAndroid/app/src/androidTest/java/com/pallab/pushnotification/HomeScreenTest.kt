package com.pallab.pushnotification

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class HomeScreenTest {

    @get:Rule
    val composeTestRule = createAndroidComposeRule<MainActivity>()

    @Test
    fun homeScreen_displaysAppTitle() {
        composeTestRule
            .onNodeWithText("Push Notification System")
            .assertIsDisplayed()
    }

    @Test
    fun homeScreen_displaysBackendStatus() {
        composeTestRule
            .onNodeWithText("Backend")
            .assertIsDisplayed()
    }

    @Test
    fun homeScreen_displaysFirebaseStatus() {
        composeTestRule
            .onNodeWithText("Firebase")
            .assertIsDisplayed()
    }

    @Test
    fun homeScreen_displaysTokenRegistered() {
        composeTestRule
            .onNodeWithText("Token Registered")
            .assertIsDisplayed()
    }

    @Test
    fun homeScreen_displaysVersion() {
        composeTestRule
            .onNodeWithText("Version")
            .assertIsDisplayed()
        composeTestRule
            .onNodeWithText("1.0")
            .assertIsDisplayed()
    }
}
