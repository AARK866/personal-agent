<template>
  <main class="login-page">
    <el-card class="login-card">
      <div class="login-brand">◈ Personal Agent</div>
      <h2>登录个人智能体平台</h2>
      <p class="muted">企业级个人助理 · Agent 工作台</p>
      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="租户编码"><el-input v-model="form.tenant_code" autocomplete="organization" /></el-form-item>
        <el-form-item label="用户名"><el-input v-model="form.username" autocomplete="username" /></el-form-item>
        <el-form-item label="密码"><el-input v-model="form.password" type="password" show-password autocomplete="current-password" @keyup.enter="submit" /></el-form-item>
        <el-button type="primary" :loading="loading" class="login-button" @click="submit">登录</el-button>
      </el-form>
    </el-card>
  </main>
</template>
<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { login } from '../api'
const router = useRouter()
const route = useRoute()
const loading = ref(false)
const form = reactive({ tenant_code: 'demo', username: 'admin', password: '' })
async function submit() {
  if (!form.username || !form.password) return ElMessage.warning('请输入用户名和密码')
  loading.value = true
  try {
    const { data } = await login(form.tenant_code, form.username, form.password)
    localStorage.setItem('access_token', data.access_token)
    localStorage.setItem('current_user', JSON.stringify(data.user))
    await router.replace(String(route.query.redirect || '/dashboard'))
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '登录失败，请检查账号密码和后端服务')
  } finally { loading.value = false }
}
</script>
