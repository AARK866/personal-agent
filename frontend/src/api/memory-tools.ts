export const kinds = {
  profile: '用户画像', preference: '偏好', semantic: '知识',
  episodic: '经历', task: '任务', relationship: '关系'
}
export type Kind = keyof typeof kinds
export type Entry = {id:number, type:Kind, content:string, importance:number, source_type?:string}
export type Version = {version:number, old_content:string|null, new_content:string, change_reason:string|null}
export type Match = {id:number, content:string, similarity:number, match_type:'exact'|'similar'}

export function searchBody(query:string, kind:Kind|'') {
  return {query:query.trim(), top_k:30, ...(kind ? {memory_types:[kind]} : {})}
}

export function previewRows(rows:Match[], currentId?:number) {
  return rows.filter(row => row.id !== currentId).slice(0, 5)
}

export function historyPage(rows:Version[]) {
  return {items:rows.slice(0,10), more:rows.length > 10}
}

// A closed dialog or a new filter invalidates earlier responses.
export function latestRequest() {
  let revision = 0
  return () => {
    const current = ++revision
    return () => current === revision
  }
}
