# {{TITLE}}

JadeUI + React + Vite（由 `jadeui init --frontend react` 生成）。

## 开发

```bash
cd frontend
npm install
npm run build
cd ..
jadeui run
```

## JAPK / 宿主打包

```bash
jadeui japk
jadeui build              # 输出名默认跟随 pyproject.toml
jadeui build -o MyApp     # 显式指定
```

未指定时读取 `pyproject.toml`：`[tool.jadeui]` → `[project].name`。

生产签名包请使用 [JadePack](https://jade.run/jadepack)。
