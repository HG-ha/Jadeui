# {{TITLE}}

JadeUI 纯 HTML + JS 项目（由 `jadeui init --frontend html` 生成）。

## 开发

```bash
jadeui doctor
jadeui run
```

## 打包前端资源（明文 JAPK）

```bash
jadeui japk
```

生产环境签名/混淆包请使用官方 [JadePack](https://jade.run/jadepack)。

## 打包宿主

```bash
jadeui build                         # 默认 Nuitka；输出名跟随 pyproject.toml
jadeui build --packager pyinstaller  # 可选 PyInstaller
jadeui build -o MyApp                # 显式指定输出名
```

未指定时，`jadeui build` / `run` / `japk` 会读取本目录 `pyproject.toml`：`[tool.jadeui]` 优先，其次 `[project].name`。
