package com.pallab.pushnotification.model

import com.google.gson.annotations.SerializedName

data class DeviceRequest(
    @SerializedName("device_token") val token: String,
    val platform: String = "android"
)
