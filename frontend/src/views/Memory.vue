<template>
  <div>
    <h2>个人记忆中心</h2>
    <el-card class="mb">
      <el-form inline>
        <el-form-item label="记忆内容"><el-input v-model="content" placeholder="记录一条长期记忆" style="width:300px"/></el-form-item>
        <el-form-item label="类型"><el-select v-model="type"><el-option label="用户画像" value="profile"/><el-option label="偏好" value="preference"/><el-option label="语义知识" value="semantic"/><el-option label="事件" value="episodic"/></el-select></el-form-item>
        <el-button type="primary" @click="add">保存记忆</el-button>
      </el-form>
    </el-card>
    <el-card>
      <el-form inline @submit.prevent="search">
        <el-form-item label="混合检索"><el-input v-model="query" placeholder="输入语义或关键词" style="width:300px"/></el-form-item>
        <el-button @click="search">检索</el-button><el-button @click="load">全部记忆</el-button>
      </el-form>
      <el-table :data="rows" class="mt">
        <el-table-column prop="type" label="类型" width="120"/>
        <el-table-column prop="content" label="记忆内容"/>
        <el-table-column prop="importance" label="重要度" width="100"/>
        <el-table-column label="操作" width="150">
          <template #default="{row}"><el-button link type="primary" @click="edit(row)">编辑</el-button><el-button link type="danger" @click="forget(row)">遗忘</el-button></template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>
<script setup lang="ts">
import {onMounted,ref} from 'vue'; import {ElMessage,ElMessageBox} from 'element-plus'
import {getMemories,createMemory,searchMemories} from '../api'
const rows=ref<any[]>([]),content=ref(''),type=ref('semantic'),query=ref('')
async function load(){rows.value=(await getMemories()).data}
async function add(){if(!content.value.trim())return;await createMemory({content:content.value,memory_type:type.value});content.value='';await load();ElMessage.success('已保存')}
async function search(){if(!query.value.trim())return load();rows.value=(await searchMemories({query:query.value,top_k:20})).data}
async function edit(row:any){const {value}=await ElMessageBox.prompt('修改记忆内容','编辑记忆',{inputValue:row.content});await (await import('../api')).updateMemory(row.id,{content:value,reason:'user_edit'});await load()}
async function forget(row:any){await ElMessageBox.confirm('确定遗忘这条记忆？','确认');await (await import('../api')).deleteMemory(row.id);await load();ElMessage.success('已遗忘')}
onMounted(load)
</script>
