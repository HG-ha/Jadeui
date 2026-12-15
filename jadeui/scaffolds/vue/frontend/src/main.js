import { createApp } from "vue";
// JadeView 3.3 不再注入 window.jade：使用官方 Web SDK，并暴露为全局供组件使用
import { jade, JadeWindow, WebContentsView, dialog, Menu } from "jadeview";
import App from "./App.vue";

Object.assign(window, { jade, JadeWindow, WebContentsView, dialog, Menu });

createApp(App).mount("#app");
