<template>
  <section class="memory">
    <header>
      <h2>记忆中心</h2>
      <el-button type="primary" :icon="Plus" @click="openEditor()">新增记忆</el-button>
    </header>
    <section class="panel">
      <form @submit.prevent="apply">
        <el-input v-model="query" :prefix-icon="Search" clearable maxlength="2000"
          placeholder="输入关键词或描述要查找的记忆" aria-label="检索记忆" @clear="apply"/>
        <el-select v-model="kind" aria-label="筛选类型" @change="apply">
          <el-option label="全部类型" value=""/>
          <el-option v-for="(name,key) in kinds" :key="key" :label="name" :value="key"/>
        </el-select>
        <el-button native-type="submit" type="primary" plain>检索</el-button>
        <el-button text @click="query=''; kind=''; apply()">重置</el-button>
      </form>
      <p v-if="error" role="alert">{{ error }} <el-button link type="primary" @click="load">重试</el-button></p>
      <div v-else v-loading="loading" class="results">
        <small aria-live="polite">{{ applied.query ? '检索结果 · 最多 30 条' : '按重要度排序 · 最多 100 条' }}　当前 {{ rows.length }} 条</small>
        <el-empty v-if="!loading && !rows.length" :description="applied.query || applied.kind ? '没有匹配的记忆' : '还没有保存记忆'"/>
        <article v-for="row in rows" :key="row.id">
          <div class="copy">
            <p>{{ row.content }}</p>
            <small><el-tag size="small" effect="plain">{{ kinds[row.type] || row.type }}</el-tag>
              重要度 {{ Math.round(row.importance*100) }}%
              <span v-if="row.source_type">{{ row.source_type==='conversation' ? '对话抽取' : '手动添加' }}</span>
            </small>
          </div>
          <div class="actions">
            <el-button link type="primary" @click="showHistory(row)">版本历史</el-button>
            <el-button link type="primary" @click="openEditor(row)">编辑与查重</el-button>
            <el-button link type="danger" :disabled="busy" @click="forget(row)">遗忘</el-button>
          </div>
        </article>
      </div>
    </section>
    <el-dialog v-model="editor" :title="editing ? '编辑记忆' : '新增记忆'" width="min(540px,94vw)"
      :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @close="resetPreview">
      <el-form label-position="top" :disabled="busy" @submit.prevent>
        <el-form-item label="记忆类型">
          <el-select v-model="draftKind" :disabled="!!editing">
            <el-option v-for="(name,key) in kinds" :key="key" :label="name" :value="key"/>
          </el-select>
        </el-form-item>
        <el-form-item label="记忆内容">
          <el-input v-model="content" type="textarea" :rows="5" maxlength="10000" placeholder="至少输入两个字符"/>
        </el-form-item>
        <el-form-item v-if="editing" label="修改原因（选填）">
          <el-input v-model="reason" maxlength="256"/>
        </el-form-item>
        <el-button :disabled="!valid" :loading="checking" @click="check">检查同类重复记忆</el-button>
      </el-form>
      <small>启用向量服务时，查重会将正文发送至已配置的服务。</small>
      <p v-if="checkError" role="alert">{{ checkError }}</p>
      <div v-if="matches" aria-live="polite">
        <p v-if="!matches.length">未找到其他候选。向量不可用时仅检查文字重复。</p>
        <template v-else>
          <p>已有以下候选，继续保存会保留两条记录。</p>
          <div v-for="item in matches" :key="item.id" class="record">
            <strong>{{ item.match_type==='exact' ? '文字重复' : '语义相似度 '+(item.similarity*100).toFixed(1)+'%' }}</strong>
            <p>{{ item.content }}</p>
          </div>
        </template>
      </div>
      <template #footer>
        <el-button :disabled="busy" @click="editor=false">取消</el-button>
        <el-button type="primary" :loading="busy" :disabled="!valid || checking || content.trim()===editing?.content"
          @click="save">{{ matches?.length ? '仍然保存' : '保存' }}</el-button>
      </template>
    </el-dialog>
    <el-drawer v-model="drawer" title="版本历史" size="min(500px,95vw)" @close="nextHistory()">
      <strong>当前内容</strong><p>{{ selected?.content }}</p>
      <el-divider/>
      <div v-for="v in versions" :key="v.version" class="record">
        <strong>第 {{ v.version }} 次修改</strong>
        <small v-if="v.change_reason">{{ v.change_reason }}</small>
        <small>修改前</small><p>{{ v.old_content ?? '无原文' }}</p>
        <small>修改后</small><p>{{ v.new_content }}</p>
      </div>
      <p v-if="historyError" role="alert">{{ historyError }}</p>
      <el-button v-if="more" :loading="reading" @click="readHistory">{{ historyError ? '重试' : '加载更早版本' }}</el-button>
      <el-empty v-else-if="!versions.length" description="还没有修改记录"/>
    </el-drawer>
  </section>
</template>

<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {Plus,Search} from '@element-plus/icons-vue'
import http from '../api/http'
import {createMemory,updateMemory,deleteMemory} from '../api'
import {kinds,historyPage,latestRequest,previewRows,searchBody} from '../api/memory-tools'
import type {Kind,Entry,Version,Match} from '../api/memory-tools'

const rows=ref<Entry[]>([]), query=ref(''), kind=ref<Kind|''>('')
const applied=ref<{query:string,kind:Kind|''}>({query:'',kind:''})
const loading=ref(false), error=ref(''), busy=ref(false)
const nextList=latestRequest(), nextCheck=latestRequest(), nextHistory=latestRequest()
function message(e:unknown){
  const status=(e as {response?:{status:number}})?.response?.status
  if(status===403) return '当前账号没有此操作权限'
  if(status===401) return '登录已失效，请重新登录'
  if(status===404) return '记忆已不存在，请刷新列表'
  return '请求失败，请检查网络后重试'
}
function apply(){
  applied.value={query:query.value.trim(),kind:kind.value}
  return load()
}
async function load(){
  const current=nextList(), filter=applied.value
  loading.value=true
  error.value=''
  rows.value=[]
  try{
    const response=filter.query
      ? await http.post<Entry[]>('/memories/search',searchBody(filter.query,filter.kind))
      : await http.get<Entry[]>('/memories',{params:{memory_type:filter.kind||undefined}})
    if(current()) rows.value=response.data
  }catch(e){if(current()) error.value=message(e)}
  finally{if(current()) loading.value=false}
}
onMounted(load)

const editor=ref(false), editing=ref<Entry>(), draftKind=ref<Kind>('semantic')
const content=ref(''), reason=ref(''), checking=ref(false), checkError=ref('')
const matches=ref<Match[]|null>(null)
const valid=computed(()=>Array.from(content.value.trim()).length>=2)
function resetPreview(){
  nextCheck()
  checking.value=false
  matches.value=null
  checkError.value=''
}
watch([content,draftKind],resetPreview,{flush:'sync'})
function openEditor(row?:Entry){
  resetPreview()
  editing.value=row
  draftKind.value=row?.type || kind.value || 'semantic'
  content.value=row?.content||''
  reason.value=''
  editor.value=true
}
async function check(){
  resetPreview()
  const current=nextCheck()
  checking.value=true
  try{
    const {data}=await http.post<Match[]>('/memories/duplicates',{
      content:content.value.trim(),memory_type:draftKind.value,top_k:6})
    if(current()) matches.value=previewRows(data,editing.value?.id)
  }catch(e){if(current()) checkError.value=message(e)}
  finally{if(current()) checking.value=false}
}
async function save(){
  if(busy.value || !valid.value) return
  busy.value=true
  try{
    const text=content.value.trim()
    if(editing.value) await updateMemory(editing.value.id,{content:text,reason:reason.value.trim()||null})
    else await createMemory({content:text,memory_type:draftKind.value})
    editor.value=false
    ElMessage.success('记忆已保存')
    await load()
  }catch(e){ElMessage.error(message(e))}
  finally{busy.value=false}
}
async function forget(row:Entry){
  try{
    await ElMessageBox.confirm('遗忘后，列表、检索和版本历史将不再显示这条记忆。数据库仍保留记录。','确认遗忘',
      {confirmButtonText:'确认遗忘',cancelButtonText:'取消',type:'warning'})
  }catch{return}
  busy.value=true
  try{await deleteMemory(row.id); ElMessage.success('已遗忘'); await load()}
  catch(e){ElMessage.error(message(e))}
  finally{busy.value=false}
}

const drawer=ref(false),selected=ref<Entry>(),versions=ref<Version[]>([])
const reading=ref(false),more=ref(false),historyError=ref('')
function showHistory(row:Entry){
  selected.value=row
  versions.value=[]
  drawer.value=true
  more.value=true
  readHistory()
}
async function readHistory(){
  const current=nextHistory()
  reading.value=true
  historyError.value=''
  try{
    const {data}=await http.get<Version[]>('/memories/'+selected.value!.id+'/versions',
      {params:{offset:versions.value.length,limit:11}})
    if(!current()) return
    const page=historyPage(data)
    versions.value.push(...page.items)
    more.value=page.more
  }catch(e){if(current()) historyError.value=message(e)}
  finally{if(current()) reading.value=false}
}
</script>

<style scoped>
.memory{max-width:1120px;margin:auto}
header,article,form,small,.actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,article{justify-content:space-between}
h2{margin:0;font-size:24px}
.panel{margin-top:20px;background:white;border:1px solid #e1e7f0;border-radius:14px;padding:20px}
form .el-input{flex:1;min-width:180px}
form .el-select{width:130px}
.el-button+.el-button{margin-left:0}
.results{min-height:180px}
article{padding:18px 0;border-top:1px solid #edf0f6}
.copy{flex:1;min-width:min(240px,100%)}
p{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.65;margin:6px 0}
small{margin:12px 0;color:#536782;overflow-wrap:anywhere}
.copy small{margin:8px 0 0}
.record{padding:14px;background:#f4f7fb;border-radius:10px;margin:12px 0}
.record strong{color:#235baa}
[role=alert]{color:#aa3241}
</style>
