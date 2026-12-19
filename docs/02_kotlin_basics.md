# Kotlin 基础（Android 方向）

## 变量与常量

```kotlin
var name: String = "Android"    // 可变变量
val version: Int = 14           // 只读常量
```

Kotlin 支持类型推断：

```kotlin
var name = "Android"
val version = 14
```

## 空安全

Kotlin 将空指针异常在编译期尽量暴露。

```kotlin
var nullable: String? = null    // 可空类型
var nonNull: String = "value"   // 非空类型

val length = nullable?.length ?: 0
nullable?.let { println(it) }
```

## 函数

```kotlin
fun sum(a: Int, b: Int): Int {
    return a + b
}

// 单表达式函数
fun sum(a: Int, b: Int) = a + b

// 默认参数与命名参数
fun greet(name: String, prefix: String = "Hello") = "$prefix, $name"
```

## 类与对象

```kotlin
class User(val name: String, var age: Int)

// 数据类，自动生成 equals/hashCode/toString/copy
data class UserDto(val id: Long, val name: String)

// 单例
object NetworkManager {
    fun request() {}
}

// 伴生对象，类似 Java static
class Utils {
    companion object {
        const val TAG = "Utils"
        fun log(msg: String) {}
    }
}
```

## 集合

```kotlin
val list = listOf("a", "b")           // 不可变
val mutableList = mutableListOf(1, 2) // 可变
val map = mapOf("key" to "value")

// 高阶函数
val evens = listOf(1, 2, 3, 4).filter { it % 2 == 0 }
val squares = listOf(1, 2, 3).map { it * it }
```

## 扩展函数

为已有类增加方法，在 Android 中非常常用。

```kotlin
fun View.dpToPx(dp: Int): Int {
    return (dp * resources.displayMetrics.density).toInt()
}
```

## 协程 Coroutine

Kotlin 协程是 Android 异步编程推荐方式，替代回调与线程。

```kotlin
import kotlinx.coroutines.*

lifecycleScope.launch {
    val result = withContext(Dispatchers.IO) {
        repository.fetchData()
    }
    updateUi(result)
}
```

常用作用域：

- `GlobalScope`：全局作用域，不推荐。
- `lifecycleScope`：与 Activity/Fragment 生命周期绑定。
- `viewModelScope`：与 ViewModel 生命周期绑定。

## 在 Android 中使用 Kotlin

- 在 `build.gradle.kts` 中默认启用 Kotlin 插件。
- 使用 `kotlin-android` 与 `kotlin-parcelize` 等插件。
- Kotlin 与 Java 可互操作，老项目可逐步迁移。
