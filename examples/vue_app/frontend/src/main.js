import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
// JadeView 3.3 不再注入 window.jade：使用官方 Web SDK，并暴露为全局供组件使用
import { jade, JadeWindow, WebContentsView, dialog, Menu } from 'jadeview'
import App from './App.vue'
import Home from './views/Home.vue'
import About from './views/About.vue'

Object.assign(window, { jade, JadeWindow, WebContentsView, dialog, Menu })

// 使用 Hash 路由（适合桌面应用）
const router = createRouter({
    history: createWebHashHistory(),
    routes: [
        { path: '/', component: Home },
        { path: '/about', component: About },
    ],
})

const app = createApp(App)
app.use(router)
app.mount('#app')

// 通知 JadeUI 后端准备好了
if (window.jade) {
    window.jade.invoke('router:ready', '')
}

