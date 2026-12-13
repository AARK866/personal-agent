<template><div><h2>工具与 MCP 集成</h2><el-card><el-form inline><el-form-item label="服务名称"><el-input v-model="name"/></el-form-item><el-form-item label="HTTPS Endpoint"><el-input v-model="endpoint" style="width:360px"/></el-form-item><el-button type="primary" @click="add">注册 MCP</el-button></el-form></el-card><el-table :data="rows" class="mt"><el-table-column prop="server_name" label="名称"/><el-table-column prop="endpoint" label="Endpoint"/><el-table-column prop="status" label="状态"/><el-table-column label="操作"><template #default="{row}"><el-button link @click="tools(row)">查看工具</el-button></template></el-table-column></el-table><pre v-if="toolList">{{JSON.stringify(toolList,null,2)}}</pre></div></template>
<script setup lang="ts">
import {onMounted,ref} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {getMcpServers,createMcpServer,getMcpTools} from '../api'
const rows=ref<any[]>([]),name=ref(''),endpoint=ref('https://'),toolList=ref<any>(null)
async function load(){rows.value=(await getMcpServers()).data}
async function add(){await createMcpServer({server_name:name.value,endpoint:endpoint.value});name.value='';await load();ElMessage.success('已注册')}
async function tools(row:any){toolList.value=(await getMcpTools(row.id)).data}
onMounted(load)
</script>
