import test from 'node:test'
import assert from 'node:assert/strict'
import {historyPage,kinds,latestRequest,previewRows,searchBody} from '../src/api/memory-tools.ts'

test('all six types are selectable',()=>{
  assert.deepEqual(Object.keys(kinds).sort(),['episodic','preference','profile','relationship','semantic','task'])
})
test('search trims text and omits an empty filter',()=>{
  assert.deepEqual(searchBody('  笔记  ',''),{query:'笔记',top_k:30})
  assert.deepEqual(searchBody('笔记','task').memory_types,['task'])
})
test('preview excludes current record and retains five others',()=>{
  const rows=Array.from({length:6},(_,id)=>({id}))
  assert.deepEqual(previewRows(rows,2).map(x=>x.id),[0,1,3,4,5])
  assert.equal(previewRows(rows).length,5)
  assert.deepEqual(previewRows([{id:1}],1),[])
})
test('lookahead row starts the next page',()=>{
  const rows=Array.from({length:12},(_,i)=>({version:12-i}))
  const first=historyPage(rows.slice(0,11))
  const rest=historyPage(rows.slice(first.items.length))
  assert.equal(first.more,true)
  assert.equal(rest.more,false)
  assert.deepEqual([...first.items,...rest.items],rows)
  assert.equal(historyPage(rows.slice(0,10)).more,false)
})
test('superseded requests cannot replace newer results',()=>{
  const begin=latestRequest()
  const first=begin(), second=begin()
  assert.equal(first(),false)
  assert.equal(second(),true)
  begin()
  assert.equal(second(),false)
})
