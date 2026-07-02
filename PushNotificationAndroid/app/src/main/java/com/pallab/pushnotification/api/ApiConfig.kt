package com.pallab.pushnotification.api

import com.pallab.pushnotification.BuildConfig

object ApiConfig {
    val BASE_URL: String = BuildConfig.BASE_URL.trimEnd('/') + "/api/v1/"
}
