plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "ir.voidnetwork.mobilebackup"
    compileSdk = 34

    defaultConfig {
        applicationId = "ir.voidnetwork.mobilebackup"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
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
    // Coroutines (used directly in BackupManager / BootCompletedReceiver)
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")

    // Core Android + Kotlin extensions — no Compose, no UI toolkit dependency.
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.4")

    // ComponentActivity + registerForActivityResult (permission dialogs, SAF picker).
    // This is the one Activity Android requires to show runtime-permission dialogs —
    // there is no way to request READ_CONTACTS / READ_CALL_LOG / READ_SMS without it.
    implementation("androidx.activity:activity-ktx:1.9.1")

    // Background work + reboot recovery
    implementation("androidx.work:work-runtime-ktx:2.9.1")

    // Settings persistence (backup location, interval, last status)
    implementation("androidx.datastore:datastore-preferences:1.1.1")

    // Storage Access Framework helper for creating/writing the single backup file
    implementation("androidx.documentfile:documentfile:1.0.1")
}
