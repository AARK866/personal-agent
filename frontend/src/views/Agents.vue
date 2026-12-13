<template>
  <div>
    <h2>Agent 团队</h2>
    <el-button type="primary" @click="create">创建 Agent</el-button>
    <el-table :data="rows" class="mt">
      <el-table-column prop="agent_name" label="名称"/><el-table-column prop="agent_type" label="类型"/>
      <el-table-column prop="description" label="职责"/><el-table-column prop="status" label="状态"/>
      <el-table-column label="操作" width="160"><template #default="{row}"><el-button link @click="addMember(row)">添加专家</el-button><el-button link type="primary" @click="run(row)">运行团队</el-button></template></el-table-column>
    </el-table>
    <el-card v-if="result" class="mt"><h3>最近一次团队运行</h3><p>{{result.answer}}</p><el-collapse><el-collapse-item title="专家输出"><pre>{{JSON.stringify(result.specialists,null,2)}}</pre></el-collapse-item></el-collapse></el-card>
  </div>
</template>
<script setup lang="ts">
import {onMounted,ref} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {getAgents,createAgent,addAgentMember,runAgentTeam} from '../api'
const rows=ref<any[]>([]),result=ref<any>(null)
async function load(){rows.value=(await getAgents()).data}
async function create(){const {value}=await ElMessageBox.prompt('Agent 名称','创建 Agent');const {value:desc}=await ElMessageBox.prompt('职责描述','Agent 职责',{inputValue:'负责专项分析与执行'});await createAgent({agent_code:`agent-${Date.now()}`,agent_name:value,agent_type:'specialist',description:desc,system_prompt:`你是${value}，${desc}`});await load()}
async function addMember(row:any){const options=rows.value.filter(x=>x.id!==row.id);if(!options.length)return ElMessage.warning('请先创建其他 Agent');const {value}=await ElMessageBox.prompt('输入专家 Agent ID，可选：'+options.map(x=>`${x.id}:${x.agent_name}`).join('、'),'添加专家');await addAgentMember(row.id,{child_agent_id:Number(value)});ElMessage.success('已加入团队')}
async function run(row:any){const {value}=await ElMessageBox.prompt('输入需要团队处理的任务','运行 Multi-Agent');result.value=(await runAgentTeam(row.id,{input_text:value})).data}
onMounted(load)
</script>
