# Android UI 开发

## 两种 UI 开发方式

1. **传统 View 系统**：XML 布局 + View / ViewGroup。
2. **Jetpack Compose**：声明式 UI，Kotlin 代码描述界面。

## XML 布局基础

布局文件位于 `res/layout/`，根节点是 ViewGroup。

常见布局：

- **LinearLayout**：线性排列，horizontal 或 vertical。
- **RelativeLayout**：相对定位。
- **ConstraintLayout**：灵活约束定位，推荐。
- **FrameLayout**：层叠布局，常用于 Fragment 容器。
- **RecyclerView**：列表/网格。

```xml
<androidx.constraintlayout.widget.ConstraintLayout
    xmlns:android="http://schemas.android.com/apk/res/android"
    android:layout_width="match_parent"
    android:layout_height="match_parent">

    <TextView
        android:id="@+id/tv_title"
        android:layout_width="wrap_content"
        android:layout_height="wrap_content"
        android:text="Hello Android"
        app:layout_constraintTop_toTopOf="parent"
        app:layout_constraintStart_toStartOf="parent" />

    <Button
        android:id="@+id/btn_click"
        android:layout_width="wrap_content"
        android:layout_height="wrap_content"
        android:text="点击"
        app:layout_constraintTop_toBottomOf="@id/tv_title"
        app:layout_constraintStart_toStartOf="parent" />
</androidx.constraintlayout.widget.ConstraintLayout>
```

## 在代码中引用视图

```kotlin
val title = findViewById<TextView>(R.id.tv_title)
title.text = "新标题"

// ViewBinding（推荐）
val binding = ActivityMainBinding.inflate(layoutInflater)
setContentView(binding.root)
binding.tvTitle.text = "新标题"
binding.btnClick.setOnClickListener { /* ... */ }
```

## RecyclerView

用于高效展示大量数据列表。

```kotlin
class MyAdapter(private val items: List<String>) :
    RecyclerView.Adapter<MyAdapter.ViewHolder>() {

    class ViewHolder(val binding: ItemLayoutBinding) :
        RecyclerView.ViewHolder(binding.root)

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
        val binding = ItemLayoutBinding.inflate(
            LayoutInflater.from(parent.context), parent, false
        )
        return ViewHolder(binding)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        holder.binding.tvItem.text = items[position]
    }

    override fun getItemCount() = items.size
}
```

## 常见控件

- TextView：显示文本
- EditText：输入框
- Button / MaterialButton：按钮
- ImageView：图片
- CheckBox / RadioButton / Switch：选择控件
- ProgressBar：进度条
- Toolbar / AppBarLayout：顶部栏
- ViewPager2：页面切换
- BottomNavigationView：底部导航

## 资源文件

- `res/values/colors.xml`：颜色
- `res/values/strings.xml`：字符串
- `res/values/themes.xml`：主题样式
- `res/drawable/`：图片与矢量图
- `res/mipmap/`：应用图标

## Material Design

Google 设计系统，Android 推荐使用 Material Components。

```xml
<com.google.android.material.button.MaterialButton
    android:layout_width="wrap_content"
    android:layout_height="wrap_content"
    android:text="Material Button" />
```
