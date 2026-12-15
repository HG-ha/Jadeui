"""{{TITLE}} - JadeUI 应用入口"""

from jadeui import Backdrop, Theme, Window

window = Window(
    title="{{TITLE}}",
    width=900,
    height=640,
    remove_titlebar=True,
    drag_regions=True,
    transparent=True,
    theme=Theme.SYSTEM,
)
window.set_backdrop(Backdrop.MICA)

if __name__ == "__main__":
    window.run()
