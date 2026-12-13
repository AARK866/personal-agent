
<template>
  <div>
    <h2>工作概览</h2>
    <el-row :gutter="16">
      <el-col :span="6" v-for="item in cards" :key="item.title">
        <el-card shadow="hover"><div class="metric">{{ item.value }}</div><div class="muted">{{ item.title }}</div></el-card>
      </el-col>
    </el-row>
    <el-card class="mt"><template #header>平台能力</template>
      <el-row :gutter="16">
        <el-col :span="8" v-for="x in features" :key="x"><el-tag>{{ x }}</el-tag></el-col>
      </el-row>
    </el-card>
  </div>
</template>
<script setup lang="ts">
const cards = [{title:'我的 Agent',value:'—'},{title:'待处理任务',value:'—'},{title:'待审批操作',value:'—'},{title:'长期记忆',value:'—'}]
const features = ['长期记忆引擎','多 Agent 协作','MCP 工具接入','后台自动化','权限审批','全链路审计']
</script>
