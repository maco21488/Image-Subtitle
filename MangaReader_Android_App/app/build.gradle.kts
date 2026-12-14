plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// manga_editor/version.py is the one place the release version is set (v1.2.3 -> versionCode 10203).
val appVersion = rootDir.resolve("../manga_editor/version.py").takeIf { it.exists() }
    ?.let { Regex("""APP_VERSION\s*=\s*"([^"]+)"""").find(it.readText())?.groupValues?.get(1) }
    ?: "0.0.1"
val appVersionCode = appVersion.split('.').map { it.toIntOrNull() ?: 0 }.let { parts ->
    parts.getOrElse(0) { 0 } * 10000 + parts.getOrElse(1) { 0 } * 100 + parts.getOrElse(2) { 0 }
}

android {
    namespace = "com.mangareader.android"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.mangareader.android"
        minSdk = 24
        targetSdk = 34
        versionCode = appVersionCode
        versionName = appVersion

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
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

    buildFeatures {
        viewBinding = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.13.0")
    implementation("androidx.activity:activity-ktx:1.7.0")
    implementation("androidx.webkit:webkit:1.11.0")
    implementation("androidx.documentfile:documentfile:1.0.1")
    implementation("com.github.junrar:junrar:8.1.1")
    implementation("org.apache.commons:commons-compress:1.21")

    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.6.1")
}
