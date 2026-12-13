<template><div><h2>自动化规则</h2><el-button type="primary" @click="create">创建周期任务</el-button><el-table :data="rows" class="mt"><el-table-column prop="name" label="名称"/><el-table-column prop="interval_seconds" label="周期（秒）"/><el-table-column prop="next_run_at" label="下次运行"/><el-table-column prop="enabled" label="启用"/><el-table-column label="操作"><template #default="{row}"><el-button link @click="toggle(row)">{{row.enabled?'停用':'启用'}}</el-button></template></el-table-column></el-table></div></template>
<script setup lang="ts">
import {onMounted,ref} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {getAutomations,createAutomation,toggleAutomation} from '../api'
const rows=ref<any[]>([])
async function load(){rows.value=(await getAutomations()).data}
async function create(){const {value:name}=await ElMessageBox.prompt('规则名称','创建自动化');const {value:interval}=await ElMessageBox.prompt('间隔秒数（最小60）','运行周期',{inputValue:'3600'});const {value:prompt}=await ElMessageBox.prompt('每次运行的 Agent 指令','任务模板');await createAutomation({name,interval_seconds:Number(interval),task_template:{prompt}});await load();ElMessage.success('自动化已创建')}
async function toggle(row:any){await toggleAutomation(row.id,!row.enabled);await load()}
onMounted(load)
</script>
