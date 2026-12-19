# Android 测试

## 测试分类

| 类型 | 说明 | 运行位置 |
|------|------|----------|
| 本地单元测试 | 不依赖 Android 框架，测试纯逻辑 | JVM |
| Android 单元测试 | 依赖 Android 环境 | 模拟器/真机 |
| 集成测试 | 测试多个组件协作 | 模拟器/真机 |
| UI 测试 | 模拟用户操作验证界面 | 模拟器/真机 |

## JUnit 本地测试

```kotlin
class CalculatorTest {
    @Test
    fun addition_isCorrect() {
        assertEquals(4, 2 + 2)
    }
}
```

## Mockito / MockK

```kotlin
// MockK（Kotlin 推荐）
val repository = mockk<UserRepository>()
coEvery { repository.getUser("1") } returns User("1", "Tom")
```

## Android 测试

```kotlin
@RunWith(AndroidJUnit4::class)
class DatabaseTest {
    private lateinit var db: AppDatabase

    @Before
    fun createDb() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).build()
    }

    @After
    @Throws(IOException::class)
    fun closeDb() {
        db.close()
    }
}
```

## Espresso UI 测试

```kotlin
@Test
fun loginButton_click_opensHome() {
    onView(withId(R.id.et_username)).perform(typeText("admin"))
    onView(withId(R.id.btn_login)).perform(click())
    onView(withId(R.id.tv_home)).check(matches(isDisplayed()))
}
```

## Compose UI 测试

```kotlin
@get:Rule
val composeTestRule = createComposeRule()

@Test
fun greetingTest() {
    composeTestRule.setContent {
        Greeting("Android")
    }
    composeTestRule.onNodeWithText("Hello, Android!").assertIsDisplayed()
}
```

## 测试金字塔

- 大量单元测试（底层，快速稳定）
- 适量集成测试
- 少量 UI 测试（顶层，运行慢）

## CI/CD

常用工具：GitHub Actions、GitLab CI、Bitrise、Jenkins。
典型流程：编译 -> 单元测试 -> Lint -> 打包 -> 分发。
