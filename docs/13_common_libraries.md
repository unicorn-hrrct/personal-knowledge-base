# Android 常用第三方库

## 网络

- **OkHttp**：HTTP 客户端。
- **Retrofit**：类型安全 REST 客户端。
- **Ktor**：Kotlin 官方网络框架。

## 图片加载

- **Coil**：Kotlin 优先，与 Coroutine 和 Compose 集成好。
- **Glide**：老牌图片加载库。
- **Picasso**：Square 出品，轻量。

## 依赖注入

- **Hilt**：基于 Dagger，Jetpack 推荐。
- **Koin**：纯 Kotlin 实现，DSL 配置简单。
- **Dagger 2**：高性能编译期注入。

## 数据库

- **Room**：Jetpack 官方 ORM。
- **ObjectBox**：高性能 NoSQL 数据库。
- **Realm**：跨平台移动数据库。
- **SQLDelight**：Kotlin 类型安全 SQL。

## 异步与响应式

- **Kotlin Coroutines / Flow**：官方推荐。
- **RxJava**：老牌响应式库。

## 导航

- **Jetpack Navigation**：单 Activity + Fragment 导航。
- **Compose Navigation**：Jetpack Navigation 的 Compose 版本。

## 权限

- **ActivityResultContracts**：官方权限请求 API。
- **Dexter**：简化权限申请流程。
- **PermissionX**：Kotlin 友好的权限框架。

## 日志

- **Timber**：日志工具，支持自定义种植树。

```kotlin
Timber.plant(Timber.DebugTree())
Timber.d("Hello %s", name)
```

## 序列化

- **Gson**：Google JSON 库。
- **Moshi**：Square 出品，支持代码生成。
- **Kotlinx Serialization**：Kotlin 官方序列化库。

## 本地数据

- **DataStore**：替代 SharedPreferences。
- **MMKV**：腾讯出品高性能键值存储。

## UI 组件

- **Lottie**：After Effects 动画渲染。
- **Material Components**：Material Design 组件。
- **Shimmer**：骨架屏加载效果。
- **SwipeRefreshLayout**：下拉刷新。

## 调试工具

- **LeakCanary**：内存泄漏检测。
- **Chucker**：拦截查看网络请求。
- **Stetho**：Facebook 调试工具。
