import { createRouter, createWebHistory } from 'vue-router'
import Shell from '../layouts/Shell.vue'
import Login from '../views/Login.vue'
import Dashboard from '../views/Dashboard.vue'
import Chat from '../views/Chat.vue'
import Memory from '../views/Memory.vue'
import Agents from '../views/Agents.vue'
import Tasks from '../views/Tasks.vue'
import Approvals from '../views/Approvals.vue'
import Integrations from '../views/Integrations.vue'
import Automations from '../views/Automations.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: Login, meta: { public: true } },
    { path: '/', component: Shell, redirect: '/dashboard', children: [
      { path: 'dashboard', component: Dashboard },
      { path: 'chat', component: Chat },
      { path: 'memory', component: Memory },
      { path: 'agents', component: Agents },
      { path: 'tasks', component: Tasks },
      { path: 'approvals', component: Approvals },
      { path: 'integrations', component: Integrations },
      { path: 'automations', component: Automations },
    ]},
  ],
})
router.beforeEach(to => {
  const token = localStorage.getItem('access_token')
  if (!to.meta.public && !token) return { path: '/login', query: { redirect: to.fullPath } }
  if (to.path === '/login' && token) return '/dashboard'
})
export default router
