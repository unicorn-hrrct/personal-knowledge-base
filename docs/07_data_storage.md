# Android 数据存储

## 存储方式对比

| 方式 | 特点 | 适用场景 |
|------|------|----------|
| SharedPreferences / DataStore | 键值对 | 配置、用户偏好 |
| DataStore Proto | 类型安全 | 结构化偏好设置 |
| Room | SQLite 封装 | 关系型本地数据库 |
| 文件存储 | 内部/外部文件 | 图片、缓存、大文件 |
| ContentProvider | 跨应用共享 | 通讯录、媒体库 |
| 网络存储 | 远端服务器 | 用户数据、云端同步 |

## SharedPreferences（已过时）

```kotlin
val prefs = getSharedPreferences("app_config", Context.MODE_PRIVATE)
prefs.edit {
    putString("username", "Tom")
    putBoolean("login", true)
}
```

## DataStore（推荐）

### Preferences DataStore

```kotlin
val Context.dataStore by preferencesDataStore(name = "settings")

val USERNAME = stringPreferencesKey("username")

// 读取
val usernameFlow: Flow<String?> = context.dataStore.data
    .map { preferences -> preferences[USERNAME] }

// 写入
context.dataStore.edit { settings ->
    settings[USERNAME] = "Tom"
}
```

### Proto DataStore

使用 Protocol Buffers 存储类型化数据。

## Room 数据库

### Entity

```kotlin
@Entity(tableName = "users")
data class User(
    @PrimaryKey val id: String,
    val name: String,
    val age: Int
)
```

### DAO

```kotlin
@Dao
interface UserDao {
    @Query("SELECT * FROM users WHERE age > :minAge")
    fun getUsersOlderThan(minAge: Int): Flow<List<User>>

    @Insert
    suspend fun insertAll(vararg users: User)

    @Delete
    suspend fun delete(user: User)
}
```

### Database

```kotlin
@Database(entities = [User::class], version = 1)
abstract class AppDatabase : RoomDatabase() {
    abstract fun userDao(): UserDao
}

val db = Room.databaseBuilder(
    applicationContext,
    AppDatabase::class.java,
    "app_database"
).build()
```

## 文件存储

### 内部存储

应用私有目录，卸载时删除。

```kotlin
val file = File(context.filesDir, "myfile.txt")
file.writeText("hello")
```

### 外部存储

Android 10+ 推荐 Scoped Storage，限制应用对外部文件的直接访问。

```kotlin
// 保存图片到公共目录示例
val values = ContentValues().apply {
    put(MediaStore.Images.Media.DISPLAY_NAME, "photo.jpg")
    put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
    put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES)
}
val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
```

## 缓存

- 内存缓存：LruCache
- 磁盘缓存：OkHttp Cache、Room、文件

```kotlin
val cache = LruCache<String, Bitmap>(4 * 1024 * 1024) // 4MB
```
