<template><div><h2>任务中心</h2><el-button type="primary" @click="create">创建异步任务</el-button><el-table :data="rows" class="mt"><el-table-column prop="id" label="任务 ID" width="100"/><el-table-column prop="name" label="任务名称"/><el-table-column prop="status" label="状态"/><el-table-column prop="created_at" label="创建时间"/></el-table></div></template>
<script setup lang="ts">
import {onMounted,ref} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {getTasks,createTask} from '../api'
const rows=ref<any[]>([])
async function load(){rows.value=(await getTasks()).data}
async function create(){const {value:name}=await ElMessageBox.prompt('任务名称','创建任务');const {value:prompt}=await ElMessageBox.prompt('任务指令','任务内容');await createTask({task_name:name,prompt});await load();ElMessage.success('任务已提交队列')}
onMounted(load)
</script>
