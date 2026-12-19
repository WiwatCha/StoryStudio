import { useEffect, useState } from 'react'

export type Job = {
  id: string; engine: string; status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  label?: string; progress: [number, number]; error?: string; finished?: number; seconds?: number; peak_gb?: number
  target?: { kind: string; character_id?: string; project_id?: string; shot_id?: string; view?: string; line_id?: string }
}
export type Queue = { jobs: Job[]; current: Job | null; queued: number; eta_s: number; avg?: Record<string, number> }
export type Live = { queue: Queue; ram: { used_gb: number; total_gb: number }; rev: number }
export type Character = {
  id: string; name: string; style: string; description: string; hero: string | null
  hero_candidates: string[]; views: Record<string, string>; refs: string[]; locked: boolean
  identity?: string; en?: Record<string, string>  // English look text for the image models
  voice?: Voice
}
export type Voice = { mode?: 'design' | 'clone'; instruct?: string; ref?: string | null; preview?: string | null }
export type LineTake = { path: string; seed: number; seconds: number; engine?: string; emotion?: string | null }
export type Line = { id?: string; speaker: string; lang: string; text: string; offset: number; takes?: LineTake[]; take?: string | null
  engine?: string | null; emotion?: string | null }
export type Take = { path: string; seed: number; quality: string; level: string; frames: number; extended?: boolean }
export type Shot = {
  id?: string; character_id: string; size: string; description: string; lighting: string; extra: string
  candidates: string[]; chosen: string | null; warning: boolean
  faces?: Record<string, number | null>
  cand_at?: Record<string, number>  // when each image arrived (image history)
  en?: Record<string, string>  // English sent to the image model, keyed by the Thai text
  camera?: string; motion?: string; duration?: number; takes?: Take[]; take?: string | null
  lines?: Line[]
}
export type Draft = { id?: string; character_id: string; size: string; description: string; en: string; lighting: string; camera: string; motion: string; duration: number }
export type Edit = {
  order: string[]; trims: Record<string, [number, number | null]>; xfade: number; subs: Record<string, string>
  burn: boolean; music: string | null; music_vol: number; keep_audio: boolean; strip: boolean; higgs_credit?: boolean; ai_label?: boolean; ai_note?: boolean
}
export type Project = {
  id: string; name: string; style: string; shots: Shot[]; aspect?: string
  story?: { idea: string; character_ids: string[]; n: number }; draft?: Draft[] | null; edit?: Edit
  exports?: { path: string; folder: string; created: number }[]
  narrator?: { instruct: string; preview?: string | null }
  voice_engine?: string
}
export type Meta = {
  sizes: Record<string, string>; lighting: Record<string, string>
  styles: Record<string, string>; views: Record<string, string>
  edit_engines?: Record<string, string>; edit_engine?: string
  cameras?: Record<string, string>; levels?: Record<string, string>
  qualities?: Record<string, { label: string; frames: number; size: [number, number] }>
  langs?: Record<string, string>; voice_presets?: Record<string, string>
  higgs_emotions?: string[]; tts_engines?: Record<string, { installed: boolean }>
}

/** Image model for sheet views and keyframes, remembered in this browser. */
export function useEngine(meta: Meta) {
  const [e, setE] = useState(() => localStorage.getItem('editEngine') || meta.edit_engine || '')
  useEffect(() => { localStorage.setItem('editEngine', e) }, [e])
  // a server started before this update sends no engine list: send none and let it use its own
  return [meta.edit_engines?.[e] ? e : meta.edit_engine, setE] as const
}


export const img = (rel: string) => `/files/${rel}`

export async function api<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body instanceof FormData || body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `ผิดพลาด (${r.status})`)
  return data as T
}

export function useLive(): Live | null {
  const [live, setLive] = useState<Live | null>(null)
  useEffect(() => {
    let ws: WebSocket, stop = false, timer: number
    const open = () => {
      ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
      ws.onmessage = e => setLive(JSON.parse(e.data))
      ws.onclose = () => { if (!stop) timer = window.setTimeout(open, 1500) }
    }
    open()
    return () => { stop = true; clearTimeout(timer); ws?.close() }
  }, [])
  return live
}

export function pendingFor(q: Queue | undefined, pred: (j: Job) => boolean): number {
  return q ? q.jobs.filter(j => (j.status === 'queued' || j.status === 'running') && pred(j)).length : 0
}

export const BACKLIGHT = /ย้อนแสง|backlit|backlight|back light|sun behind|silhouette/i

/** Placeholder text for a job that has not finished yet. */
export const waitText = (j: Job) =>
  j.status === 'running' ? `กำลังวาด ${j.progress[1] ? Math.round(100 * j.progress[0] / j.progress[1]) : 0}%` : 'รอคิว'

export function activeJobs(q: Queue | undefined, pred: (j: Job) => boolean): Job[] {
  return q ? q.jobs.filter(j => (j.status === 'queued' || j.status === 'running') && pred(j)) : []
}
