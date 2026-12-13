<template><div><h2>审批中心</h2><el-table :data="rows"><el-table-column prop="id" label="审批 ID"/><el-table-column prop="action" label="操作"/><el-table-column prop="risk_level" label="风险等级"/><el-table-column prop="created_at" label="申请时间"/><el-table-column label="操作"><template #default="{row}"><el-button link type="success" @click="decide(row,true)">批准</el-button><el-button link type="danger" @click="decide(row,false)">拒绝</el-button></template></el-table-column></el-table></div></template>
<script setup lang="ts">
import {onMounted,ref} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {getApprovals,approveApproval,rejectApproval} from '../api'
const rows=ref<any[]>([])
async function load(){rows.value=(await getApprovals()).data}
async function decide(row:any,yes:boolean){const {value:comment}=await ElMessageBox.prompt('审批意见（可选）',yes?'批准操作':'拒绝操作',{inputValue:''});if(yes)await approveApproval(row.id,{comment});else await rejectApproval(row.id,{comment});await load();ElMessage.success('审批已提交')}
onMounted(load)
</script>
