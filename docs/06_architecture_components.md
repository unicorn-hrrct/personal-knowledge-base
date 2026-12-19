# Android 架构组件

## 推荐应用架构

Google 推荐 MVVM 架构 + Repository 模式：

UI 层 -> ViewModel -> Repository -> 数据源（网络/数据库）

## ViewModel

负责为 UI 准备数据，生命周期独立于 Activity/Fragment。

```kotlin
class NewsViewModel(private val repository: NewsRepository) : ViewModel() {
    private val _news = MutableLiveData<List<Article>>()
    val news: LiveData<List<Article>> = _news

    fun loadNews() {
        viewModelScope.launch {
            _news.value = repository.getNews()
        }
    }
}
```

## LiveData

生命周期感知的数据持有者。

```kotlin
val currentName: MutableLiveData<String> by lazy {
    MutableLiveData<String>()
}

currentName.observe(owner) { name ->
    // 仅在活跃状态时收到更新
}
```

## Flow（推荐）

Kotlin 协程中的响应式数据流，更适合现代 Android 开发。

```kotlin
class UserRepository {
    fun getUsers(): Flow<List<User>> = flow {
        emit(api.fetchUsers())
    }.flowOn(Dispatchers.IO)
}

// 在 ViewModel 中
val users: StateFlow<List<User>> = repository.getUsers()
    .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), emptyList())

// 在 Compose 中
val users by viewModel.users.collectAsState()
```

## Repository 模式

统一数据访问入口，屏蔽数据来源。

```kotlin
class UserRepository(
    private val api: UserApi,
    private val dao: UserDao
) {
    suspend fun getUser(id: String): User {
        return try {
            api.getUser(id).also { dao.insert(it) }
        } catch (e: Exception) {
            dao.getUser(id)
        }
    }
}
```

## Room 持久化库

SQLite 的抽象层，使用注解定义数据库。

```kotlin
@Entity(tableName = "users")
data class UserEntity(
    @PrimaryKey val id: String,
    val name: String
)

@Dao
interface UserDao {
    @Query("SELECT * FROM users")
    fun getAll(): Flow<List<UserEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(user: UserEntity)
}

@Database(entities = [UserEntity::class], version = 1)
abstract class AppDatabase : RoomDatabase() {
    abstract fun userDao(): UserDao
}
```

## DataStore

轻量级数据持久化，替代 SharedPreferences。

```kotlin
val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "settings")

val COUNTER_KEY = intPreferencesKey("counter")

context.dataStore.edit { settings ->
    settings[COUNTER_KEY] = settings[COUNTER_KEY]?.plus(1) ?: 0
}
```

## WorkManager

用于可延迟、有保证的后台任务。

```kotlin
val uploadWork = OneTimeWorkRequestBuilder<UploadWorker>()
    .setConstraints(Constraints.Builder()
        .setRequiredNetworkType(NetworkType.CONNECTED)
        .build())
    .build()

WorkManager.getInstance(context).enqueue(uploadWork)
```

## Hilt 依赖注入

简化依赖注入的 Jetpack 库。

```kotlin
@HiltAndroidApp
class MyApplication : Application()

@AndroidEntryPoint
class MainActivity : AppCompatActivity()

@HiltViewModel
class MainViewModel @Inject constructor(
    private val repository: UserRepository
) : ViewModel()
```
