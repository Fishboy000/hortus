import org.gradle.api.tasks.Sync

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// android/app 的上两级 = 仓库根（与桌面端共用的 app/ 与 web/）
val gardenRoot = rootProject.projectDir.parentFile

// 按 ABI 分包：Chaquopy 只认 ndk.abiFilters、和 AGP 的 splits.abi 互斥，所以改成构建参数——
//   gradle assembleDebug -PhortusAbi=arm64-v8a   → 真机包（只带 arm64 的 Python 原生库）
//   gradle assembleDebug -PhortusAbi=x86_64      → 模拟器包（BlueStacks）
//   不带参数 → 两个 ABI 都打进一个包（~30MB 压缩后的原生库）
val targetAbi: String = (project.findProperty("hortusAbi") as String?)?.trim().orEmpty()

// 默认更新清单地址（latest.json）：「检查更新」在 SharedPreferences 里没存地址时用它。
// 构建时传 -PhortusUpdateUrl=https://…/latest.json 写入；不传则留空，由用户在 App 设置→关于里填。
val updateUrl: String = ((project.findProperty("hortusUpdateUrl") as String?) ?: "").trim()
    .replace("\\", "\\\\").replace("\"", "\\\"")

// 构建时可用 -PhortusVersionName / -PhortusVersionCode 覆盖；默认值跟仓库版本走。
val appVersionName: String = ((project.findProperty("hortusVersionName") as String?) ?: "0.3.6").trim()
val appVersionCode: Int = ((project.findProperty("hortusVersionCode") as String?) ?: "18").trim().toIntOrNull() ?: 18

// 发布签名：由 CI / 本机环境变量提供；没配密钥时 release 沿用 debug 签名（方便源码自建验证）。
//   HORTUS_KEYSTORE_FILE / HORTUS_KEYSTORE_PASSWORD / HORTUS_KEY_ALIAS / HORTUS_KEY_PASSWORD
val releaseStoreFile: String = System.getenv("HORTUS_KEYSTORE_FILE")?.trim().orEmpty()
val buildPythonExe: String = System.getenv("HORTUS_BUILD_PYTHON")?.trim()?.takeIf { it.isNotEmpty() }
    ?: File(gardenRoot, if (System.getProperty("os.name").lowercase().contains("win"))
        ".venv/Scripts/python.exe" else ".venv/bin/python").absolutePath

// 后端与前端各自先拷到 build/ 再打包：
// 直接 srcDir 仓库根会把 .venv / tests / data / backups 一起卷进 APK。
val stagePython = tasks.register<Sync>("stagePython") {
    from(File(gardenRoot, "app")) {
        exclude("**/__pycache__/**", "**/*.pyc")
    }
    into(layout.buildDirectory.dir("generated/python-src/app"))
}

val stageWeb = tasks.register<Sync>("stageWeb") {
    from(File(gardenRoot, "web")) {
        exclude("assets/pet/**")   // 桌宠动画素材不搬
        exclude("ext/**")          // 拓展工具包不搬
    }
    into(layout.buildDirectory.dir("generated/web-assets/web"))
}

android {
    namespace = "com.hortus.mobile"
    compileSdk = 35
    buildToolsVersion = "35.0.0"   // 本地 SDK 已装 35.0.0；不写会默认去下 34.0.0

    defaultConfig {
        applicationId = "com.hortus.mobile"
        minSdk = 24
        targetSdk = 35
        versionCode = appVersionCode
        versionName = appVersionName
        buildConfigField("String", "UPDATE_URL", "\"$updateUrl\"")
        ndk {
            // 真机 arm64；模拟器 x86_64。传 -PhortusAbi=<abi> 只打那一个 ABI 的包（见文件头注释）
            abiFilters += if (targetAbi.isNotEmpty()) listOf(targetAbi)
                          else listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        if (releaseStoreFile.isNotEmpty() && file(releaseStoreFile).exists()) {
            create("release") {
                storeFile = file(releaseStoreFile)
                storePassword = System.getenv("HORTUS_KEYSTORE_PASSWORD") ?: ""
                keyAlias = System.getenv("HORTUS_KEY_ALIAS") ?: ""
                keyPassword = System.getenv("HORTUS_KEY_PASSWORD") ?: ""
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
            isMinifyEnabled = false
        }
    }

    buildFeatures {
        buildConfig = true          // MainActivity 读 BuildConfig.UPDATE_URL（检查更新的默认地址）
    }

    packaging {
        jniLibs {
            // 原生 .so 以 deflate 压进 APK（安装时由系统解压）：libpython / libcrypto / libsqlite3 等
            // 不压时每个 ABI 约 12MB，压缩后约 4MB
            useLegacyPackaging = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(layout.buildDirectory.dir("generated/web-assets").get().asFile)
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        // 构建机用项目自己的 .venv（Python 3.11），可用 HORTUS_BUILD_PYTHON 覆盖
        buildPython(buildPythonExe)
        pip {
            // 后端运行所需（requirements.txt 的手机子集；ffmpeg / Send2Trash / tkwebview 不装）
            install("pillow")
            install("cryptography")
            install("pypinyin")
            install("tinytag")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(layout.buildDirectory.dir("generated/python-src").get().asFile)
        }
    }
}

// 生成目录必须先于 Chaquopy 的 Python 打包与 assets 合并就绪
tasks.configureEach {
    if (name.contains("PythonSources") || (name.startsWith("generate") && name.endsWith("PythonRequirements"))) {
        dependsOn(stagePython)
    }
    if (name.startsWith("merge") && name.endsWith("Assets")) {
        dependsOn(stageWeb)
    }
}
tasks.named("preBuild") {
    dependsOn(stagePython, stageWeb)
}

dependencies {
    // 互联同步扫码：纯 Java 的 QR 解码核心（相机预览由 ScanActivity 用原生 Camera API 驱动）
    implementation("com.google.zxing:core:3.5.3")
}
