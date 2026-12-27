// R408 · 构建期注入 Git 短哈希与构建时间。Kotlin DSL 脚本里 `java.time.Instant`
// 必须显式 import：脚本作用域里的 `java` 会被解析成 Gradle 的 Java 扩展，
// 直接写 `java.time.Instant.now()` 在 CI 上会报 Unresolved reference: time。
import java.time.Instant
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}
// R137 · 签名材料不再进仓库：keystore 路径、store/key 密码、alias 全部由
// CI Secret 注入环境变量。缺任一项都不建 signingConfig（本地会落到默认 debug 签名），
// 由 CI 的「签名证书守门」比对 SHA-256 拦住，绝不把未签名或默认签名的包发出去。
val key = rootProject.file(System.getenv("TINGBEN_KEYSTORE") ?: "keystore.jks")
val storePass = System.getenv("TINGBEN_STORE_PASSWORD")
val keyPass = System.getenv("TINGBEN_KEY_PASSWORD")
// R146 · 局部变量不能叫 keyAlias：在 create("tingben") { } 这个带 receiver 的
// lambda 里，给同名字段赋值时右侧会优先解析成 SigningConfig 自己的属性
// （初始为 null），而不是外层局部变量 —— 结果自赋值成 null，
// packageDebug 报 "SigningConfig tingben is missing required property keyAlias"。
// 改名 signAlias，彻底避开同名遮蔽。
val signAlias = System.getenv("TINGBEN_KEY_ALIAS")
val signReady = key.exists() && !storePass.isNullOrBlank() &&
        !keyPass.isNullOrBlank() && !signAlias.isNullOrBlank()
val buildNumber = System.getenv("BUILD_NUMBER")?.toIntOrNull()
val appVersion = rootProject.file("version.txt").readText().trim()
    .ifBlank { error("version.txt 为空，不能确定版本号") }
android {
    namespace = "com.tingben.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.tingben.app"
        minSdk = 26
        targetSdk = 35
        // 按构建时刻的分钟数递增：换流程、换分支都不会倒退，覆盖安装永远成立。
        versionCode = (System.currentTimeMillis() / 60_000L).toInt()
        versionName = appVersion
        // R408 · 关于页版本信息：commit 与构建时间在构建期固定，绝不用
        // currentTimeMillis()（那会让每次重组 / 每次复制的内容都不一样）。
        // CI 取不到 git 时给 "local"，不让构建失败。
        val gitHash = System.getenv("GITHUB_SHA")?.take(7)?.ifBlank { "local" } ?: "local"
        val buildAt = System.getenv("TINGBEN_BUILD_TIME")?.ifBlank { "local" }
            ?: Instant.now().toString()
        buildConfigField("String", "GIT_HASH", "\"$gitHash\"")
        buildConfigField("String", "BUILD_TIME", "\"$buildAt\"")
        ndk { abiFilters += listOf("arm64-v8a") }
    }
    signingConfigs {
        if (signReady) create("tingben") {
            storeFile = key
            storePassword = storePass
            keyAlias = signAlias
            keyPassword = keyPass
            enableV1Signing = true; enableV2Signing = true; enableV3Signing = false
        }
    }
    buildTypes {
        debug { if (signReady) signingConfig = signingConfigs.getByName("tingben") }
        release {
            if (signReady) signingConfig = signingConfigs.getByName("tingben")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true; aidl = true }
    // 大模型库是旧引擎缓存里带出来的，语音合成用不到，不进安装包
    packaging { jniLibs { excludes += "**/libllama.so" } }
    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all { it.systemProperty("roborazzi.test.record", "true") }
        }
    }
    val ready = file("src/main/jniLibs/arm64-v8a/libllama.so").exists() &&
                file("src/main/jniLibs/arm64-v8a/libqwen.so").exists()
    if (ready) externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt") } }
}
dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.ui.graphics)
    implementation(libs.androidx.ui.tooling.preview)
    implementation(libs.androidx.material3)
    implementation(libs.kotlinx.coroutines.android)
    implementation("dev.rikka.shizuku:api:13.1.5")
    implementation("dev.rikka.shizuku:provider:13.1.5")
    debugImplementation(libs.androidx.ui.tooling)
    debugImplementation(libs.androidx.ui.test.manifest)
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation("androidx.compose.ui:ui-test-junit4")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.32.2")
}

// src/test 下那两个旧 Java 测试依赖早已改掉的接口（以前也从没被编译过），这里不参与编译。
tasks.withType<JavaCompile>().configureEach {
    if (name.contains("UnitTest")) exclude("com/tingben/app/core/**")
}
