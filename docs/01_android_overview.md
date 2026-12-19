# Android 原生开发概览

## 什么是 Android 原生开发

Android 原生开发指使用 Android SDK 和官方推荐语言（Kotlin / Java）为 Android 平台构建应用。原生应用能够直接调用 Android 系统 API，性能最优、体验最贴近系统。

## 主流开发语言

- **Kotlin**：Google 官方首选语言，2019 年起成为 Android 一等公民。语法简洁、空安全、协程支持好。
- **Java**：传统 Android 开发语言，生态庞大，大量老项目仍在使用。
- **C/C++**：通过 Android NDK 用于游戏、音视频、图像处理等高性能场景。

## Android 系统架构

1. **Linux 内核**：进程管理、内存管理、驱动、网络、安全。
2. **硬件抽象层（HAL）**：为上层提供统一硬件接口。
3. **Android Runtime（ART）**：应用运行环境，负责字节码编译与执行。
4. **原生 C/C++ 库**：SQLite、OpenGL、WebKit、Media 等。
5. **Java API 框架**：Activity Manager、Window Manager、Content Provider、View System 等。
6. **系统应用**：电话、短信、联系人、浏览器等。

## 应用基本组成

- **Activity**：一个带有用户界面的屏幕单元。
- **Service**：后台运行组件，无界面。
- **BroadcastReceiver**：监听系统或应用广播。
- **ContentProvider**：跨应用数据共享。

## 应用入口

每个 Android 应用都有一个 `AndroidManifest.xml`，其中声明了包名、组件、权限、最低 SDK 等。

```xml
<application
    android:allowBackup="true"
    android:icon="@mipmap/ic_launcher"
    android:label="@string/app_name">
    <activity android:name=".MainActivity"
        android:exported="true">
        <intent-filter>
            <action android:name="android.intent.action.MAIN" />
            <category android:name="android.intent.category.LAUNCHER" />
        </intent-filter>
    </activity>
</application>
```

## 开发环境

- **Android Studio**：官方 IDE，基于 IntelliJ IDEA，内置模拟器、布局编辑器、Profiler。
- **Gradle**：构建工具，管理依赖、打包 APK/AAB。
- **ADB**：Android Debug Bridge，调试、安装、查看日志。

## APK 与 AAB

- **APK**：Android 应用包，可直接安装。
- **AAB**：Android App Bundle，Google Play 推荐格式，支持按设备动态分发。
