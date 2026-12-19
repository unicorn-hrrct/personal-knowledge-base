# Android 原生开发最佳实践

## 架构原则

1. **分离关注点**：UI、业务逻辑、数据源分离。
2. **数据驱动 UI**：使用 ViewModel + LiveData/Flow。
3. **单 Activity 多 Fragment**：配合 Navigation 组件。
4. **Repository 模式**：统一数据来源。

## 生命周期管理

- 不要在 Activity/Fragment 中直接持有长期引用。
- 使用 lifecycleScope、viewModelScope 管理协程。
- 避免在 onDestroy 后更新 UI。

## 线程与协程

- UI 更新必须在主线程。
- 网络、数据库、文件操作放在 IO 线程。
- 使用 suspend 函数与 Flow 替代回调地狱。

## 空安全

- 优先使用 Kotlin 非空类型。
- 对可空变量使用 ?.、?:、let 安全调用。
- 避免在 Java 互操作中出现 NullPointerException。

## 权限处理

```kotlin
val requestPermissionLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission()
) { isGranted: Boolean ->
    if (isGranted) {
        // 已授权
    } else {
        // 拒绝
    }
}

requestPermissionLauncher.launch(Manifest.permission.CAMERA)
```

## 配置变更

- 使用 ViewModel 保存配置变更时的数据。
- 避免在 AndroidManifest 中简单设置 `android:configChanges` 逃避重建。

## 深色模式与主题

- 在 `themes.xml` 和 `themes.xml(night)` 中定义。
- 使用 DayNight 主题自动适配。
- 对 Compose 使用 `isSystemInDarkTheme()`。

## 适配不同屏幕

- 使用 ConstraintLayout、权重、资源限定符。
- 提供不同分辨率图片。
- 对平板使用多窗格布局。

## 安全

- 敏感数据加密存储（EncryptedSharedPreferences / Keystore）。
- 网络请求使用 HTTPS。
- 不要在代码中硬编码密钥，使用 native 或服务器下发。
- 启用 R8 混淆和代码压缩。

## 国际化

- 字符串统一放在 `res/values/strings.xml`。
- 提供多语言 `res/values-zh/strings.xml`。
- 日期、数字使用 Locale 格式化。

## 发布与监控

- 使用 Android App Bundle 发布。
- 接入 Firebase Crashlytics 监控崩溃。
- 使用 Google Play Console 查看性能指标。

## 持续学习

- 关注 Android Developers 官方文档。
- 跟进 Kotlin、Compose、AGP 新版本。
- 参考官方示例应用 Now in Android。
