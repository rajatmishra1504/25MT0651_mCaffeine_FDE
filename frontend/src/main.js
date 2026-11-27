import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LoginView from './views/LoginView.vue'
import PoListView from './views/PoListView.vue'
import PoFormView from './views/PoFormView.vue'
import PoDetailView from './views/PoDetailView.vue'
import { auth } from './store'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: LoginView, meta: { public: true } },
    { path: '/', component: PoListView },
    { path: '/pos/new', component: PoFormView },
    { path: '/pos/:id', component: PoDetailView, props: true },
    { path: '/pos/:id/edit', component: PoFormView, props: true },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

// Not signed in? Go to the login page first, then come back.
router.beforeEach((to) => {
  if (!to.meta.public && !auth.token) return { path: '/login', query: { next: to.fullPath } }
})

createApp(App).use(router).mount('#app')
