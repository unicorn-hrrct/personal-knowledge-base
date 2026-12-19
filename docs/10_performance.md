# Android 性能优化

## 布局优化

- 减少布局层级，优先使用 ConstraintLayout。
- 避免过度绘制（Overdraw），开启 GPU 调试。
- 使用 `ViewStub` 延迟加载不常用布局。
- 使用 RecyclerView 替代 ListView。

## 内存优化

### 避免内存泄漏

- 不要让长生命周期对象持有短生命周期对象引用。
- 使用弱引用或生命周期感知组件。
- 匿名内部类持有外部类引用时注意生命周期。

### Bitmap 优化

```kotlin
val options = BitmapFactory.Options().apply {
    inJustDecodeBounds = true
}
BitmapFactory.decodeResource(resources, R.id.image, options)
options.inSampleSize = calculateInSampleSize(options, reqWidth, reqHeight)
options.inJustDecodeBounds = false
val bitmap = BitmapFactory.decodeResource(resources, R.id.image, options)
```

### 使用 LargeHeap

仅在必要时开启：

```xml
<application android:largeHeap="true" ... />
```

## 启动优化

- 减少 Application 和 Activity 的 onCreate 工作量。
- 使用懒加载、异步初始化。
- 使用 Startup 库管理初始化顺序。

## 卡顿优化

- 避免在主线程执行耗时操作。
- 使用 Systrace、Profiler 分析卡顿。
- 减少 UI 线程的 View 绘制复杂度。

## 电量优化

- 减少 GPS、网络、唤醒锁的使用。
- 使用 WorkManager 批量处理后台任务。
- 使用 Doze 和 App Standby 友好策略。

## APK 体积优化

- 开启代码压缩（ProGuard / R8）。
- 使用 Android App Bundle。
- 移除未使用资源：`shrinkResources true`。
- 使用 WebP 替代 PNG/JPEG。

## 网络优化

- 合并请求，减少网络往返。
- 使用缓存策略（Cache-Control、ETag）。
- 压缩请求体与响应体。

## Profiler 工具

- CPU Profiler：分析方法耗时。
- Memory Profiler：查看内存分配与泄漏。
- Network Profiler：监控网络请求。
- Energy Profiler：分析电量消耗。
