"""{{TITLE}} - JadeUI + React 入口"""

import os

from jadeui import Window

WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


def main() -> None:
    index = os.path.join(WEB_DIR, "index.html")
    if not os.path.isfile(index):
        print("错误: 请先构建 React 前端")
        print("  cd frontend")
        print("  npm install")
        print("  npm run build")
        raise SystemExit(1)

    Window(title="{{TITLE}}", width=1000, height=700).run(web_dir="web")


if __name__ == "__main__":
    main()
