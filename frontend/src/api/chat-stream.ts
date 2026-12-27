/** Consume a finite POST SSE stream, without treating an unexpected EOF as success. */
export async function consumeChatStream(
  body: ReadableStream<Uint8Array>,
  onToken: (content: string) => void,
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let completed = false
  let done = false

  function processFrame(frame: string) {
    let event = 'message'
    const data: string[] = []
    for (const line of frame.split(/\r?\n/)) {
      // SSE comments/heartbeats carry no data.
      if (line.startsWith(':')) continue
      const colon = line.indexOf(':')
      const field = colon < 0 ? line : line.slice(0, colon)
      let value = colon < 0 ? '' : line.slice(colon + 1)
      if (value.startsWith(' ')) value = value.slice(1)
      if (field === 'event') event = value
      if (field === 'data') data.push(value)
    }
    if (!data.length) return
    if (done) throw new Error('收到结束事件后的额外数据')
    const value = JSON.parse(data.join('\n'))
    if (event === 'error') {
      throw new Error(typeof value?.message === 'string' ? value.message : 'Agent 执行失败')
    }
    if (event === 'token') {
      if (completed || typeof value?.content !== 'string') throw new Error('流式响应格式异常')
      onToken(value.content)
    } else if (event === 'completed') {
      if (completed) throw new Error('重复的完成事件')
      const validId = (id: unknown) => typeof id === 'number' && Number.isInteger(id) && id > 0
      if (!validId(value?.conversation_id) || !validId(value?.user_message_id)
          || !validId(value?.assistant_message_id) || typeof value?.run_id !== 'string' || !value.run_id) {
        throw new Error('完成事件缺少消息保存信息')
      }
      completed = true
    } else if (event === 'done') {
      if (!completed || value?.status !== 'completed') {
        throw new Error('回答未成功保存')
      }
      done = true
    }
  }

  function processBuffer() {
    const frames = buffer.split(/\r?\n\r?\n/)
    buffer = frames.pop() || ''
    for (const frame of frames) processFrame(frame)
  }

  try {
    while (!done) {
      const chunk = await reader.read()
      if (chunk.done) {
        buffer += decoder.decode()
        processBuffer()
        break
      }
      buffer += decoder.decode(chunk.value, { stream: true })
      processBuffer()
    }
    if (!completed || !done) throw new Error('连接提前结束，回答状态未确认')
  } finally {
    // Release the network body even on syntax errors or user abort.
    try { await reader.cancel() } catch { /* already closed or aborted */ }
    reader.releaseLock()
  }
}
