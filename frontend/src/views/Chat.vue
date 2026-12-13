<template>
  <div class="chat-layout">
    <aside class="conversation-panel">
      <div class="conversation-head">
        <strong>对话</strong>
        <el-button type="primary" size="small" @click="newConversation">新建</el-button>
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
        <div v-if="!messages.length" class="empty-chat">
          <h3>今天有什么可以帮你？</h3>
          <p>你可以让我分析资料、制定计划、整理知识或协助完成工作。</p>
        </div>
        <div v-for="m in messages" :key="m.id || m.localId" :class="['message-row', m.role]">
          <div class="avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
          <div class="message-content"><b>{{ m.role === 'user' ? '你' : '个人助理' }}</b><p>{{ m.content }}</p></div>
        </div>
      </div>
      <div class="composer">
        <el-input v-model="input" type="textarea" :rows="3" resize="none"
          placeholder="输入消息，Enter 发送，Shift + Enter 换行..."
          @keydown.enter.exact.prevent="send" />
        <div class="composer-foot">
          <span class="muted">模型回答由服务端配置的 LLM Provider 提供</span>
          <el-button type="primary" :loading="loading" :disabled="!conversationId || !input.trim()" @click="send">发送</el-button>
        </div>
      </div>
    </section>
  </div>
</template>
<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createConversation, getConversations, getMessages } from '../api'

type Message = { id?: number; localId?: string; role: 'user'|'assistant'; content: string }
const conversations = ref<any[]>([])
const conversationId = ref<number | null>(null)
const messages = ref<Message[]>([])
const input = ref('')
const loading = ref(false)
const connected = ref(false)
const messageBox = ref<HTMLElement>()

async function loadConversations() {
  const { data } = await getConversations()
  conversations.value = data
  if (!conversationId.value && data.length) await selectConversation(data[0].id)
}
async function newConversation() {
  try {
    const { data } = await createConversation()
    conversations.value.unshift(data)
    await selectConversation(data.id)
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail || '创建会话失败') }
}
async function selectConversation(id: number) {
  conversationId.value = id
  const { data } = await getMessages(id)
  messages.value = data
  scrollBottom()
}
function scrollBottom() { nextTick(() => { if (messageBox.value) messageBox.value.scrollTop = messageBox.value.scrollHeight }) }

async function send() {
  const text = input.value.trim()
  if (!text || loading.value) return
  if (!conversationId.value) await newConversation()
  if (!conversationId.value) return
  input.value = ''
  messages.value.push({ localId: `u-${Date.now()}`, role: 'user', content: text })
  const assistant: Message = { localId: `a-${Date.now()}`, role: 'assistant', content: '' }
  messages.value.push(assistant)
  loading.value = true
  connected.value = true
  scrollBottom()
  try {
    const token = localStorage.getItem('access_token')
    const response = await fetch(`/api/v1/conversations/${conversationId.value}/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ content: text }),
    })
    if (!response.ok || !response.body) {
      const body = await response.json().catch(() => ({}))
      throw new Error(body.detail || `请求失败 (${response.status})`)
    }
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split('\n\n')
      buffer = frames.pop() || ''
      for (const frame of frames) {
        const event = frame.match(/^event:\s*(.+)$/m)?.[1]
        const dataLine = frame.match(/^data:\s*(.+)$/m)?.[1]
        if (!dataLine) continue
        const data = JSON.parse(dataLine)
        if (event === 'token') assistant.content += data.content || ''
        if (event === 'error') throw new Error(data.message || 'Agent 执行失败')
        scrollBottom()
      }
    }
    await loadConversations()
  } catch (e: any) {
    assistant.content = assistant.content || `执行失败：${e.message}`
    ElMessage.error(e.message || '发送失败')
  } finally {
    loading.value = false
    connected.value = false
    scrollBottom()
  }
}
onMounted(async () => {
  try { await loadConversations() }
  catch { ElMessage.error('加载会话失败，请重新登录'); }
})
</script>
