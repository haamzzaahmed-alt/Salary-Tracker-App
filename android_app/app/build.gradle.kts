plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val appVerCode = (project.findProperty("appVersionCode") as String?)?.toIntOrNull() ?: 10
val ksPath = System.getenv("ANDROID_KEYSTORE_PATH")
val ksPass = System.getenv("ANDROID_KEYSTORE_PASS")
val ksAlias = System.getenv("ANDROID_KEYSTORE_ALIAS") ?: "salarytracker"

android {
    namespace = "com.salarytracker.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.salarytracker.app"
        minSdk = 24
        targetSdk = 34
        versionCode = appVerCode
        versionName = "1.0.$appVerCode"
        buildConfigField("String", "APP_BASE_URL", "\"https://salary-tracker-bot.vercel.app\"")
    }

    buildFeatures {
        buildConfig = true
    }

    signingConfigs {
        if (!ksPath.isNullOrBlank() && !ksPass.isNullOrBlank() && file(ksPath).exists()) {
            create("fixed") {
                storeFile = file(ksPath)
                storeType = "PKCS12"
                storePassword = ksPass
                keyAlias = ksAlias
                keyPassword = ksPass
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
            }
        }
    }

    buildTypes {
        val fixedSigning = signingConfigs.findByName("fixed")
        release {
            isMinifyEnabled = false
            if (fixedSigning != null) signingConfig = fixedSigning
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
        debug {
            isMinifyEnabled = false
            if (fixedSigning != null) signingConfig = fixedSigning
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
}
