import { useCallback, useEffect, useState } from 'react'
import { api, useLive, type Meta } from './api'
import CharacterPage from './CharacterPage'
import StoryboardPage from './StoryboardPage'
import QueueBar from './QueueBar'

export default function App() {
  const [tab, setTab] = useState<'char' | 'board'>('char')
  const [meta, setMeta] = useState<Meta | null>(null)
  const [err, setErr] = useState('')
  const live = useLive()
  const onError = useCallback((e: unknown) => setErr(e instanceof Error ? e.message : String(e)), [])
  useEffect(() => { api<Meta>('GET', '/api/meta').then(setMeta).catch(onError) }, [onError])

  return (
    <div className="app">
      <header>
        <b className="logo">Story Studio</b>
        <nav>
          <button className={tab === 'char' ? 'on' : ''} onClick={() => setTab('char')}>👤 ตัวละคร</button>
          <button className={tab === 'board' ? 'on' : ''} onClick={() => setTab('board')}>🖼 สตอรีบอร์ด</button>
        </nav>
      </header>
      {err && <div className="error" onClick={() => setErr('')}>{err} <small>(แตะเพื่อปิด)</small></div>}
      {meta && (tab === 'char'
        ? <CharacterPage live={live} meta={meta} onError={onError} />
        : <StoryboardPage live={live} meta={meta} onError={onError} />)}
      <QueueBar live={live} onError={onError} />
    </div>
  )
}
