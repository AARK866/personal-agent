<template>
  <div class="chat-layout">
    <aside class="conversation-panel">
      <div class="conversation-head">
        <strong>对话</strong>
        <el-button type="primary" size="small" :disabled="loading || pageLoading" @click="newConversation">新建</el-button>
      </div>
      <div v-for="item in conversations" :key="item.id"
           class="conversation-item" :class="{ active: item.id === conversationId }"
           @click="selectConversation(item.id)">
        <span>{{ item.title || '新对话' }}</span>
      </div>
      <el-empty v-if="!conversations.length" description="还没有对话" :image-size="70" />
    </aside>
    <section class="chat-main">
      <header class="chat-title">
        <div><h2>个人智能助理</h2><span class="muted">基于 LangGraph Runtime · SSE 实时输出</span></div>
        <el-tag :type="connected ? 'success' : 'info'">{{ connected ? '正在生成' : '就绪' }}</el-tag>
      </header>
      <div ref="messageBox" class="messages">
        <div v-if="nextBeforeId !== null" style="text-align: center; margin-bottom: 16px">
          <el-button size="small" :loading="pageLoading" :disabled="loading" @click="loadOlder">加载更早消息</el-button>
        </div>
        <div v-if="!messages.length && !pageLoading" class="empty-chat">
          <h3>今天有什么可以帮你？</h3>
          <p>你可以让我分析资料、制定计划、整理知识或协助完成工作。</p>
        </div>
        <div v-for="m in messages" :key="m.id || m.localId" :class="['message-row', m.role]">
          <div class="avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
          <div class="message-content"><b>{{ m.role === 'user' ? '你' : '个人助理' }}</b><p>{{ m.content }}</p><small v-if="m.pending" class="muted">未同步到历史记录</small></div>
        </div>
      </div>
      <div class="composer">
        <el-input v-model="input" type="textarea" :rows="3" resize="none"
          placeholder="输入消息，Enter 发送，Shift + Enter 换行..."
          @keydown.enter.exact.prevent="send" />
        <div class="composer-foot">
          <span class="muted">模型回答由服务端配置的 LLM Provider 提供</span>
          <el-button v-if="loading" type="danger" plain :disabled="stopping || !connected" @click="stop">停止生成</el-button>
          <el-button v-else type="primary" :disabled="pageLoading || !conversationId || !input.trim()" @click="send">发送</el-button>
        </div>
      </div>
    </section>
  </div>
</template>
<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createConversation, getConversations, getMessagePage } from '../api'
import { consumeChatStream } from '../api/chat-stream'

type Message = { id?: number; localId?: string; role: 'user'|'assistant'; content: string; pending?: boolean }
type MessagePage = { items: Message[]; has_more: boolean; next_before_id: number | null }

const conversations = ref<any[]>([])
const conversationId = ref<number | null>(null)
const messages = ref<Message[]>([])
const nextBeforeId = ref<number | null>(null)
const input = ref('')
const loading = ref(false)
const connected = ref(false)
const stopping = ref(false)
const pageLoading = ref(false)
const messageBox = ref<HTMLElement>()
let controller: AbortController | null = null
let disposed = false

function scrollBottom() {
  nextTick(() => { if (messageBox.value) messageBox.value.scrollTop = messageBox.value.scrollHeight })
}

async function fetchLatest(id: number) {
  const { data } = await getMessagePage(id)
  const page = data as MessagePage
  if (disposed || conversationId.value !== id) return
  messages.value = page.items
  nextBeforeId.value = page.has_more ? page.next_before_id : null
  scrollBottom()
}

async function loadConversations() {
  const { data } = await getConversations()
  if (disposed) return
  conversations.value = data
}

async function selectConversation(id: number) {
  if (loading.value || pageLoading.value || disposed) return
  pageLoading.value = true
  conversationId.value = id
  messages.value = []
  nextBeforeId.value = null
  try { await fetchLatest(id) }
  catch { if (!disposed) ElMessage.error('加载消息失败') }
  finally { pageLoading.value = false }
}

async function newConversation() {
  if (loading.value || pageLoading.value || disposed) return
  pageLoading.value = true
  try {
    const { data } = await createConversation()
    if (disposed) return
    conversations.value.unshift(data)
    conversationId.value = data.id
    messages.value = []
    nextBeforeId.value = null
    await fetchLatest(data.id)
  } catch (e: any) {
    if (!disposed) ElMessage.error(e?.response?.data?.detail || '创建会话失败')
  } finally { pageLoading.value = false }
}

async function loadOlder() {
  const id = conversationId.value, before = nextBeforeId.value
  if (id === null || before === null || pageLoading.value || loading.value) return
  pageLoading.value = true
  try {
    const { data } = await getMessagePage(id, before)
    if (disposed || conversationId.value !== id) return
    const page = data as MessagePage
    const existing = new Set(messages.value.map(m => m.id))
    const height = messageBox.value?.scrollHeight || 0
    const top = messageBox.value?.scrollTop || 0
    messages.value = [...page.items.filter(m => !existing.has(m.id)), ...messages.value]
    nextBeforeId.value = page.has_more ? page.next_before_id : null
    await nextTick()
    if (messageBox.value) messageBox.value.scrollTop = top + messageBox.value.scrollHeight - height
  } catch { if (!disposed) ElMessage.error('加载更早消息失败') }
  finally { pageLoading.value = false }
}

function stop() {
  if (!controller || stopping.value) return
  stopping.value = true
  controller.abort()
}

async function send() {
  const text = input.value.trim(), id = conversationId.value
  if (!text || id === null || loading.value || pageLoading.value || disposed) return
  input.value = ''
  const nonce = Date.now()
  messages.value.push({ localId: `u-${nonce}`, role: 'user', content: text, pending: true })
  const assistant = reactive<Message>({ localId: `a-${nonce}`, role: 'assistant', content: '', pending: true })
  messages.value.push(assistant)
  loading.value = connected.value = true
  stopping.value = false
  const current = new AbortController()
  controller = current
  scrollBottom()
  try {
    const token = localStorage.getItem('access_token')
    const response = await fetch(`/api/v1/conversations/${id}/stream`, {
      method: 'POST', signal: current.signal,
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token || ''}` },
      body: JSON.stringify({ content: text }),
    })
    if (!response.ok || !response.body) {
      const body = await response.json().catch(() => ({}))
      throw new Error(typeof body.detail === 'string' ? body.detail : `请求失败 (${response.status})`)
    }
    if (!response.headers.get('content-type')?.includes('text/event-stream')) {
      await response.body.cancel()
      throw new Error('服务端未返回事件流')
    }
    await consumeChatStream(response.body, content => {
      if (!disposed && !current.signal.aborted) {
        assistant.content += content
        scrollBottom()
      }
    })
  } catch (e: any) {
    if (!disposed) {
      if (current.signal.aborted) ElMessage.info('已请求停止，正在同步聊天记录')
      else ElMessage.error(e?.message || '发送失败')
    }
  } finally {
    if (controller === current) controller = null
    connected.value = false
    // Never replay the POST automatically. Reload what actually committed;
    // discard provisional text rather than present it as a stored reply.
    if (!disposed && conversationId.value === id) {
      try { await fetchLatest(id) }
      catch { ElMessage.warning('暂时无法同步记录，请重新打开会话确认') }
      try { await loadConversations() }
      catch { /* successfully saved messages remain available */ }
    }
    loading.value = false
    stopping.value = false
    scrollBottom()
  }
}

onBeforeUnmount(() => {
  disposed = true
  controller?.abort()
})
onMounted(async () => {
  pageLoading.value = true
  try { await loadConversations() }
  catch { if (!disposed) ElMessage.error('加载会话失败，请重新登录') }
  finally { pageLoading.value = false }
  if (!disposed && conversationId.value === null && conversations.value.length) {
    await selectConversation(conversations.value[0].id)
  }
})
</script>
