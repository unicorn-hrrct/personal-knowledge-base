# Jetpack Compose

## 什么是 Jetpack Compose

Jetpack Compose 是 Google 推出的现代声明式 UI 工具包，使用 Kotlin 代码直接描述界面，无需 XML。

## 基本 Composable

```kotlin
@Composable
fun Greeting(name: String) {
    Text(text = "Hello, $name!")
}
```

所有 Compose UI 函数都使用 `@Composable` 注解。

## 状态管理

Compose 通过状态驱动重组。

```kotlin
@Composable
fun Counter() {
    var count by remember { mutableIntStateOf(0) }

    Column {
        Text(text = "Count: $count")
        Button(onClick = { count++ }) {
            Text("增加")
        }
    }
}
```

- **remember**：在重组中保持状态。
- **mutableStateOf**：创建可观察状态。
- **rememberSaveable**：在配置变更后保存状态。

## ViewModel + Compose

```kotlin
@Composable
fun UserScreen(viewModel: UserViewModel = viewModel()) {
    val user by viewModel.user.collectAsState()
    Text(user.name)
}
```

## 常见布局

```kotlin
@Composable
fun LayoutDemo() {
    Column(
        modifier = Modifier.fillMaxSize(),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Text("第一行")
        Text("第二行")
        Button(onClick = {}) { Text("按钮") }
    }
}
```

常用布局：Column、Row、Box、LazyColumn、LazyRow、LazyVerticalGrid。

## 列表

```kotlin
@Composable
fun UserList(users: List<User>) {
    LazyColumn {
        items(users) { user ->
            UserItem(user)
        }
    }
}
```

## Modifier

Modifier 用于设置尺寸、边距、背景、点击等。

```kotlin
Text(
    text = "示例",
    modifier = Modifier
        .fillMaxWidth()
        .padding(16.dp)
        .background(Color.Gray)
        .clickable { /* ... */ }
)
```

## 主题与样式

```kotlin
@Composable
fun MyApp() {
    MaterialTheme {
        Surface {
            Greeting("Android")
        }
    }
}
```

## 导航

使用 Jetpack Navigation for Compose：

```kotlin
@Composable
fun AppNavHost(navController: NavHostController) {
    NavHost(navController = navController, startDestination = "home") {
        composable("home") { HomeScreen() }
        composable("detail/{id}") { backStackEntry ->
            val id = backStackEntry.arguments?.getString("id")
            DetailScreen(id)
        }
    }
}
```

## Compose 与传统 View 互操作

- 在 Compose 中嵌入 View：`AndroidView`
- 在 View 中嵌入 Compose：`ComposeView`

```kotlin
AndroidView(factory = { context ->
    WebView(context).apply {
        loadUrl("https://developer.android.com")
    }
})
```
