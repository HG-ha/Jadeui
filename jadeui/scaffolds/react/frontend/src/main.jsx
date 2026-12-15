import React from "react";
import { createRoot } from "react-dom/client";
// JadeView 3.3 不再注入 window.jade：使用官方 Web SDK，并暴露为全局供组件使用
import { jade, JadeWindow, WebContentsView, dialog, Menu } from "jadeview";
import App from "./App.jsx";

Object.assign(window, { jade, JadeWindow, WebContentsView, dialog, Menu });

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
