# Android 网络请求

## 网络权限

```xml
<uses-permission android:name="android.permission.INTERNET" />
```

Android 9+ 默认禁止明文 HTTP，如需使用需配置 `network_security_config.xml`。

## HttpURLConnection（原生）

```kotlin
val url = URL("https://api.example.com/data")
val connection = url.openConnection() as HttpURLConnection
connection.requestMethod = "GET"
val response = connection.inputStream.bufferedReader().readText()
```

## OkHttp

主流网络库，由 Square 开发。

```kotlin
val client = OkHttpClient()

val request = Request.Builder()
    .url("https://api.example.com/data")
    .build()

client.newCall(request).enqueue(object : Callback {
    override fun onFailure(call: Call, e: IOException) {}

    override fun onResponse(call: Call, response: Response) {
        val body = response.body?.string()
    }
})
```

## Retrofit

类型安全的 HTTP 客户端，基于 OkHttp，推荐用于 REST API。

```kotlin
interface GitHubApi {
    @GET("users/{user}/repos")
    suspend fun listRepos(@Path("user") user: String): List<Repo>

    @POST("users")
    suspend fun createUser(@Body user: User): Response<User>
}

val retrofit = Retrofit.Builder()
    .baseUrl("https://api.github.com/")
    .addConverterFactory(GsonConverterFactory.create())
    .build()

val api = retrofit.create(GitHubApi::class.java)
```

## 解析 JSON

常用库：Gson、Moshi、Kotlinx Serialization。

```kotlin
// Gson
val user = Gson().fromJson(jsonString, User::class.java)

// Kotlinx Serialization
@Serializable
data class User(val id: Int, val name: String)
val user = Json.decodeFromString<User>(jsonString)
```

## 图片加载

### Coil（Kotlin 推荐）

```kotlin
Image(
    painter = rememberAsyncImagePainter("https://example.com/image.jpg"),
    contentDescription = null
)
```

### Glide

```kotlin
Glide.with(context)
    .load("https://example.com/image.jpg")
    .into(imageView)
```

## WebSocket

```kotlin
val request = Request.Builder().url("wss://echo.websocket.org").build()
val listener = object : WebSocketListener() {
    override fun onMessage(webSocket: WebSocket, text: String) {
        // 处理消息
    }
}
client.newWebSocket(request, listener)
```

## 网络状态监听

使用 ConnectivityManager：

```kotlin
val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
val networkInfo = cm.activeNetworkInfo
val isConnected = networkInfo?.isConnected == true
```
