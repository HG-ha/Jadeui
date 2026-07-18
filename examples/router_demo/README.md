# Router Demo

内置路由系统示例，展示多页面应用的实现。

## 功能

- 后端驱动的路由
- 自动生成侧边栏导航
- 主题切换（浅色/深色/跟随系统）
- 动态页面加载

## 运行

```bash
python app.py
```

## 打包

在 `examples/router_demo` 目录下执行：

```bash
jadeui build app.py -o router_demo
```

## 文件结构

```
router_demo/
├── app.py              # Python 后端，定义路由
└── web/
    ├── _app.html       # 自动生成的框架
    ├── css/
    │   └── jadeui.css  # 内置样式
    └── pages/          # 页面模板
        ├── home.html
        ├── dashboard.html
        ├── users.html
        └── ...
```

## 添加新页面

```python
router.page("/new", "pages/new.html", title="新页面", icon="📄")
```

