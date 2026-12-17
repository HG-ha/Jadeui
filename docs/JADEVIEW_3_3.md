# JadeView 3.3 的 Python 用法

[返回 JadeUI README](../README.md)

## 版本与安装

本页针对 JadeUI 的 Windows SDK（Python 3.7+、WebView2 Runtime）。
窗口与 WebView 对象、窗口级 IPC、类型化事件已在 [PyPI `jadeui==3.3.0`](https://pypi.org/project/jadeui/3.3.0/) 提供。
本页标为 **源码新增** 的接口随 [#5](https://github.com/HG-ha/Jadeui/pull/5) 合入，尚不在该 PyPI 版本中。
在包含该提交的 SDK 仓库根目录安装源码后再运行相应示例：

```bash
python -m pip install -e .
```

SDK 默认使用 JadeView 原生 `v3.3.0` 同标签的构建。安装了新 SDK 也不代表已有的 DLL 支持每个新增接口；
如有问题，先用 `jadeui doctor` 检查当前 DLL，并用下文的能力查询判断是否可用。

## 同一窗口内的两个 WebView

`Window.id` 标识原生窗口，`WebView.id` 标识页面。设置标题、关闭窗口用 `Window`；
要让某个页面导航、执行脚本或调整布局，就用该页面的 `WebView`。

| 场景 | Python 接口 |
| --- | --- |
| 添加或列出视图 | `window.add_webview(url, bounds=...)`、`window.webviews` |
| 获取或设置默认视图 | `window.default_webview`（可能为 `None`）、`window.set_default_webview(view)` |
| 从视图找到父窗口 | `view.parent_window_id`，再传给 `Window.get_window_by_id()` |
| 向默认视图发消息 | `ipc.send(window_id, channel, message)` |
| 向指定视图发消息 | `ipc.send_to_view(webview_id, channel, message)` |

`view.evaluate()`、`view.navigate()`、`view.set_bounds()` 返回 `Request`；
`request.ok` 只代表请求已被受理。要取执行结果，可在不阻塞窗口或事件回调的代码中
`request.wait(timeout=...)`，也可以在异步函数中 `await request`。

### IPC：收到的是哪个 ID

`ipc.on()` 和 `ipc.register_handler()` 默认给回调传**父窗口 ID**。用它查找窗口、切换标题或做最小化，原有 Python 代码不用改。
**源码新增**：注册时传 `source_webview=True`，第一个参数改为发起 `jade.invoke()` 的 **WebView ID**。
需要主动发消息给这个来源视图时，用 `ipc.send_to_view()`；如果只想返回 `jade.invoke()` 的结果，直接从回调 `return`。

在任意目录新建 `app.py` 和 `web/index.html`。此示例需要上面说明的源码版本，也需要前端能访问示例中的 Web SDK CDN。

`app.py`：

```python
from pathlib import Path

from jadeui import IPCManager, JadeUIApp, LocalServer, Window


def main():
    app = JadeUIApp()
    server = LocalServer()
    server.start(root_path=str(Path(__file__).with_name("web").resolve()))
    ipc = IPCManager()

    @ipc.on("identify-window")
    def identify_window(window_id, _message):
        return str(window_id)

    @ipc.on("identify-view", source_webview=True)
    def identify_view(webview_id, _message):
        return str(webview_id)

    @app.on_ready
    def open_window():
        window = Window(title="两个 WebView", with_webview=False).show()
        page = server.get_url()
        window.add_webview(page, bounds=(0, 0, "50%", "100%"))
        window.add_webview(page, bounds=("50%", 0, "50%", "100%"))

    app.run()


if __name__ == "__main__":
    main()
```

`web/index.html`：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>IPC 来源</title>
</head>
<body>
<button id="identify" type="button">查询来源</button>
<p id="result" role="status"></p>
<script type="module">
  import { jade } from "https://cdn.jsdelivr.net/npm/jadeview@1.1.0/index.js";

  const result = document.querySelector("#result");
  document.querySelector("#identify").addEventListener("click", async () => {
    try {
      const windowId = await jade.invoke("identify-window", "");
      const viewId = await jade.invoke("identify-view", "");
      result.textContent = `窗口 ${windowId} / WebView ${viewId}`;
    } catch (error) {
      result.textContent = String(error);
    }
  });
</script>
</body>
</html>
```

在 Windows 上执行 `python app.py`，分别点击两边的 **查询来源**。两边的窗口 ID 应相同，WebView ID 应不同。
单窗口 IPC 的完整示例见 [ipc_demo](../examples/ipc_demo)。

### 页面事件

`window.on_page_loaded()` 等窗口级回调仍归属于父窗口，`on_page_loaded()` 的参数仍是页面 URL。
要区分具体视图，可从 `jadeui` 导入 `on_webview_event`，调用 `on_webview_event(view.id, event_type, callback)`；`0` 订阅该视图的所有类型。
结构化回调字典可同时读取 `window_id`、`webview_id` 和 `data`。
也可以用 `on_app_event()`、`on_window_event()` 订阅其他层级。
事件编号见[原生事件类型](https://github.com/JadeViewDocs/docs/blob/main/docs/docs/v3api/messaging/event-types.md#事件类型常量)。

保留返回的 `EventSubscription`，不再需要事件时调用 `unsubscribe()`。返回 `True` 表示已提交注销，不表示在途回调已经全部结束。
SDK 会等运行库确认后再释放自身持有的回调。

## 指定资源投递方式（源码新增）

`System.register_resource_ex()` 接收本地文件的绝对路径。它使用 **WebView ID**，
不同于以 `window_id` 定位默认视图的 `System.register_resource()`。

| `mode` | 适用情况 |
| --- | --- |
| `"controlled"`（默认） | 受控处理；可用 `webview_id=0` 注册为全局资源，默认有效期约 6 秒 |
| `"native"` | Windows 原生文件投递；要求已就绪的私有 WebView、独占命名 Profile、永久有效期（`ttl_seconds=-1`）及硬链接支持 |

显式选择 `"native"` 不会自动回退；不符合条件时返回 `None`。先用
`System.get_resource_capabilities(view.id)` 查询能力，需要时由应用改用 `"controlled"`。
受控模式使用返回的同源路径，原生模式使用返回的 HTTPS URL；前端直接用返回值，不要自行补 `jade://` 前缀。

```python
from pathlib import Path

from jadeui import System


def register_image(view, path):
    url = System.register_resource_ex(
        str(Path(path).resolve()), webview_id=view.id, ttl_seconds=60, mode="controlled"
    )
    if url is None:
        raise RuntimeError("资源注册失败")
    return url, System.get_resource_delivery_mode(url, webview_id=view.id)
```

`System.get_resource_delivery_mode()` 返回 `"controlled"`、`"native"` 或 `None`。
查询原生资源的实际模式需要等待 UI 线程，不要在 UI 线程调用。不再使用资源时调用 `System.unregister_resource(url)`。更多限制见
[本地协议服务](https://github.com/JadeViewDocs/docs/blob/main/docs/docs/v3api/resources/local-server-api.md)。

## 在宿主内读取 JAPK 文件（源码新增）

如果只是让网页加载包内的 HTML、CSS、JS 或图片，继续用 `Window(...).run(japk="app.japk")`，不需要挂载或 WinFsp。
只有 Python 宿主需要按普通文件路径读包内文件时，才使用只读挂载。Windows 上先安装 WinFsp 2.x，并用
`Japk.mount_capabilities()` 确认 `available` 为 `True`。包不会被整包解压。

下面的函数在 JadeView 初始化后使用。挂载文件包时省略 `mount_root`，
默认把 `app.japk` 挂到同级的 `app/`。

```python
from pathlib import Path

from jadeui import Japk


def read_index(package_path):
    caps = Japk.mount_capabilities()
    if not caps or not caps["available"]:
        raise RuntimeError("JAPK 挂载不可用，请检查 WinFsp")

    archive_id = Japk.register(package_path)
    try:
        mount_id = Japk.mount(archive_id)
        try:
            root = Japk.mount_root(mount_id)
            if root is None:
                raise RuntimeError("未取得 JAPK 挂载路径")
            return (Path(root) / "index.html").read_bytes()
        finally:
            if not Japk.unmount(mount_id):
                raise RuntimeError(f"未能卸载 JAPK 挂载点 {mount_id}")
    finally:
        Japk.unregister(archive_id)
```

已用 `Japk.load_bytes()` 加载的包可用 `Japk.register_loaded()` 登记，挂载时必须显式指定 `mount_root`。
`Japk.register()`、`register_loaded()`、`mount()` 失败会抛 `JapkError`；
`Japk.mount_state(mount_id)` 可查看 `healthy` 与 `active_handles`，查不到返回 `None`。
卸载前先关闭文件、目录迭代器和映射；挂载点仍被占用时，先释放占用再重试。
详见 [JAPK 原生文档](https://github.com/JadeViewDocs/docs/blob/main/docs/docs/v3api/resources/japk.md)。
