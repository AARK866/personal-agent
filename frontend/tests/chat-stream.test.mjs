import test from 'node:test'
import assert from 'node:assert/strict'
import { consumeChatStream } from '../src/api/chat-stream.ts'

const encoder = new TextEncoder()
const frame = (kind, value) => `event: ${kind}\ndata: ${JSON.stringify(value)}\n\n`
const completion = {run_id:'run', conversation_id:1, user_message_id:2, assistant_message_id:3}
const success = frame('completed', completion) + frame('done', {status: 'completed'})

function body(text, byteSize = 1) {
  const data = encoder.encode(text)
  let offset = 0
  return new ReadableStream({
    pull(controller) {
      if (offset >= data.length) controller.close()
      else {
        controller.enqueue(data.subarray(offset, offset + byteSize))
        offset += byteSize
      }
    },
  })
}

test('split UTF-8 characters and SSE frames reconstruct the text', async () => {
  let output = ''
  const stream = body(frame('token', {content:'你好\n世界'}) + success)
  await consumeChatStream(stream, text => output += text)
  assert.equal(output, '你好\n世界')
  assert.equal(stream.locked, false)
})
test('CRLF, comments, and multi-line JSON data', async () => {
  let output = ''
  await consumeChatStream(body(': ping\r\n\r\nevent: token\r\ndata: {\r\ndata: "content":"ok"}\r\n\r\n' +
    success.replaceAll('\n','\r\n'), 3), value => output += value)
  assert.equal(output, 'ok')
})
test('premature EOF is not success', async () => {
  const stream = body(frame('token', {content:'partial'}))
  await assert.rejects(consumeChatStream(stream, () => {}), /提前结束/)
  assert.equal(stream.locked, false)
})
test('done without completion and failed status are rejected', async () => {
  await assert.rejects(consumeChatStream(body(frame('done', {})), () => {}), /未成功保存/)
  await assert.rejects(consumeChatStream(body(frame('completed', completion) + frame('done', {status:'failed'})), () => {}), /未成功保存/)
})
test('provider error and malformed frame release the reader', async () => {
  for (const text of [frame('error', {message:'safe error'}), 'event: token\ndata: invalid\n\n']) {
    const stream = body(text)
    await assert.rejects(consumeChatStream(stream, () => {}))
    assert.equal(stream.locked, false)
  }
})
test('duplicate completed and token after completed are rejected', async () => {
  for (const text of [frame('completed', completion) + success, frame('completed', completion) + frame('token', {content:'invalid'})]) {
    await assert.rejects(consumeChatStream(body(text), () => {}))
  }
})
test('network abort releases the reader', async () => {
  const stream = new ReadableStream({ start(controller) { controller.error(new DOMException('aborted','AbortError')) } })
  await assert.rejects(consumeChatStream(stream, () => {}), { name: 'AbortError' })
  assert.equal(stream.locked, false)
})

test('invalid completion payload is not accepted', async () => {
  await assert.rejects(consumeChatStream(body(frame('completed', {run_id:'only-run'}) + frame('done', {status:'completed'})), () => {}), /缺少消息保存信息/)
})
