# Android 后台处理

## 后台执行限制

Android 8.0（API 26）起对后台 Service 进行了严格限制，推荐使用更合适的组件。

## 后台任务选型

| 场景 | 推荐方案 |
|------|----------|
| 立即执行、与生命周期相关 | 协程 + lifecycleScope/viewModelScope |
| 延迟执行、有保证 | WorkManager |
| 定时任务 | WorkManager + 重复任务 或 AlarmManager |
| 长时间运行、用户感知 | Foreground Service |
| 系统事件响应 | BroadcastReceiver（限制较多） |

## Kotlin 协程

```kotlin
lifecycleScope.launch {
    val data = withContext(Dispatchers.IO) {
        fetchFromNetwork()
    }
    updateUi(data)
}
```

常用 Dispatcher：

- Dispatchers.Main：主线程，更新 UI。
- Dispatchers.IO：磁盘与网络操作。
- Dispatchers.Default：CPU 密集型任务。
- Dispatchers.Unconfined：非受限调度。

## WorkManager

适合需要保证执行的后台任务，即使应用退出或重启也会执行。

```kotlin
class UploadWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        return try {
            uploadFiles()
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        }
    }
}

val workRequest = OneTimeWorkRequestBuilder<UploadWorker>()
    .setConstraints(
        Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .setRequiresBatteryNotLow(true)
            .build()
    )
    .build()

WorkManager.getInstance(context).enqueue(workRequest)
```

## Foreground Service

适合用户可见的后台任务，如音乐播放、定位追踪。

```kotlin
class MusicService : Service() {
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val notification = createNotification()
        startForeground(1, notification)
        // 执行任务
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
```

Android 12+ 需要 `FOREGROUND_SERVICE` 及对应类型权限。

## AlarmManager

用于在指定时间触发操作。

```kotlin
val alarmManager = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
val pendingIntent = PendingIntent.getBroadcast(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)
alarmManager.setExact(AlarmManager.RTC_WAKEUP, triggerTime, pendingIntent)
```

## JobScheduler

Android 5.0+ 引入，WorkManager 底层也使用它。

## 定时轮询替代方案

- 短周期：协程 delay + Flow
- 长周期：WorkManager PeriodicWorkRequest（最短 15 分钟）
