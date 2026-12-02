import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './assets/appearance.css'
import router from './router'
import App from './App.vue'
import { STORAGE_KEY, readAppearance, applyAppearance } from './utils/appearance'

// Apply before mounting; teleported dialogs and every module inherit the same palette.
applyAppearance(readAppearance())
window.addEventListener('storage', event => {
  if (event.key === STORAGE_KEY || event.key === null) applyAppearance(readAppearance())
})

const app = createApp(App)

app.use(ElementPlus)
app.use(router)
app.mount('#app')
