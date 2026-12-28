import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { Quasar, Notify, Dialog, Dark } from 'quasar'
import '@quasar/extras/material-icons/material-icons.css'
import 'quasar/src/css/index.sass'
import './css/app.scss'

import App from './App.vue'
import router from './router'

const savedDark = localStorage.getItem('dmse_dark_mode') === 'true'
Dark.set(savedDark)

const app = createApp(App)

app.use(createPinia())
app.use(Quasar, {
  plugins: { Notify, Dialog, Dark },
  config: {
    brand: {
      primary: '#131139',
      secondary: '#2a2660',
      accent: '#e34234',
      dark: '#16162e',
      'dark-page': '#0a0a1f',
      positive: '#10b981',
      negative: '#e34234',
      info: '#3b82f6',
      warning: '#f59e0b'
    },
    notify: {
      position: 'top-right',
      timeout: 3600
    }
  }
})
app.use(router)
app.mount('#app')
