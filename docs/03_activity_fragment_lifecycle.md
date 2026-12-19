# Activity 与 Fragment 生命周期

## Activity 生命周期

Activity 是 Android 四大组件之一，代表一个屏幕。系统通过回调方法管理其状态。

主要生命周期回调：

| 回调 | 说明 |
|------|------|
| onCreate | Activity 首次创建，初始化 UI、恢复状态 |
| onStart | Activity 对用户可见 |
| onResume | Activity 获取焦点，可交互 |
| onPause | 失去焦点，部分可见或进入后台 |
| onStop | 完全不可见 |
| onRestart | 从停止状态重新启动 |
| onDestroy | Activity 被销毁，释放资源 |

生命周期图：onCreate -> onStart -> onResume -> onPause -> onStop -> onDestroy

```kotlin
class MainActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
    }

    override fun onResume() {
        super.onResume()
        // 恢复动画、定位、传感器等
    }

    override fun onPause() {
        super.onPause()
        // 暂停动画、释放临时资源
    }
}
```

## 启动模式

在 AndroidManifest.xml 中配置 `launchMode`：

- **standard**：默认模式，每次启动都创建新实例。
- **singleTop**：栈顶复用。
- **singleTask**：单任务栈，复用实例。
- **singleInstance**：独立任务栈。

## Fragment 生命周期

Fragment 依赖 Activity 存在，有自己的生命周期回调。

| 回调 | 说明 |
|------|------|
| onAttach | 与 Activity 关联 |
| onCreate | 创建 Fragment |
| onCreateView | 创建并返回视图 |
| onViewCreated | 视图创建完成，初始化 UI |
| onStart | 对用户可见 |
| onResume | 可交互 |
| onPause | 失去焦点 |
| onStop | 不可见 |
| onDestroyView | 视图层级被销毁 |
| onDestroy | Fragment 销毁 |
| onDetach | 与 Activity 解除关联 |

```kotlin
class HomeFragment : Fragment(R.layout.fragment_home) {
    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        val textView = view.findViewById<TextView>(R.id.tv_title)
        textView.text = "首页"
    }
}
```

## ViewModel 管理生命周期

ViewModel 在配置变更（如旋转屏幕）时存活，避免数据丢失。

```kotlin
class MainViewModel : ViewModel() {
    private val _count = MutableLiveData(0)
    val count: LiveData<Int> = _count

    fun increment() {
        _count.value = _count.value?.plus(1)
    }
}

// 在 Activity 中使用
val viewModel: MainViewModel by viewModels()
viewModel.count.observe(this) { count ->
    textView.text = count.toString()
}
```

## LiveData 与生命周期感知

LiveData 只在观察者处于活跃生命周期时才会通知更新，避免内存泄漏。

```kotlin
val userLiveData: LiveData<User> = repository.getUser()
userLiveData.observe(viewLifecycleOwner) { user ->
    updateUi(user)
}
```
