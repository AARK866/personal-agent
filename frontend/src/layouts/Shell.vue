
<template>
  <el-container class="shell">
    <el-aside width="224px" class="sidebar">
      <div class="brand">◈ Personal Agent</div>
      <el-menu router :default-active="$route.path" background-color="#0b1730" text-color="#c8d5ea" active-text-color="#fff">
        <el-menu-item index="/dashboard">工作台</el-menu-item>
        <el-menu-item index="/chat">个人助理</el-menu-item>
        <el-menu-item index="/memory">记忆中心</el-menu-item>
        <el-menu-item index="/agents">Agent 团队</el-menu-item>
        <el-menu-item index="/tasks">任务中心</el-menu-item>
        <el-menu-item index="/approvals">审批中心</el-menu-item>
        <el-menu-item index="/integrations">工具与 MCP</el-menu-item>
        <el-menu-item index="/automations">自动化规则</el-menu-item>
      </el-menu>
      <div class="sidebar-foot">Enterprise Edition</div>
    </el-aside>
    <el-container>
      <el-header class="topbar">
        <span>企业级个人智能体工作平台</span>
        <el-button text @click="logout">退出</el-button>
      </el-header>
      <el-main><router-view /></el-main>
    </el-container>
  </el-container>
</template>
<script setup lang="ts">
import { useRouter } from 'vue-router'
const router = useRouter()
function logout() { localStorage.removeItem('access_token'); router.push('/login') }
</script>
