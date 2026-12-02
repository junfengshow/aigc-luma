import { useState } from 'react'
import { Image as ImageIcon, Settings } from 'lucide-react'
import type { ModelConfig } from '../../lib/config'
import type { RunSummary } from '../content/types'
import { ImageProject } from './ImageProject'

interface WorkspaceProps {
  runs: RunSummary[]
  config: ModelConfig
  ready: boolean
  onSettings: () => void
}

export function ImageWorkspace({ runs, config, ready, onSettings }: WorkspaceProps) {
  const eligible = runs.filter((run) => run.status === 'completed')
  const preferred = eligible.find((run) => run.mode === 'live' && run.scenario === 'normal') ?? eligible[0]
  const [selected, setSelected] = useState('')
  const current = eligible.find((run) => run.id === selected) ?? preferred

  return (
    <div className="image-workspace">
      <section className="card image-source">
        <div className="card-heading">
          <h2><ImageIcon size={19}/> 内容来源</h2>
          {!ready && <button className="button secondary small" type="button" onClick={onSettings}>
            <Settings size={15}/> 配置生图 API Key
          </button>}
        </div>
        {current ? (
          <label className="image-field">选择内容运行
            <select value={current.id} onChange={(event) => setSelected(event.target.value)}>
              {eligible.map((run) => (
                <option key={run.id} value={run.id}>
                  {run.dataset} · {new Date(run.created_at).toLocaleString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' })}
                  {run.mode === 'demo' ? ' · 本地模式' : ''}
                </option>
              ))}
            </select>
          </label>
        ) : <p className="mode-note">完成一次内容生成并通过质量检查后，即可制作配图。</p>}
      </section>
      {current && <ImageProject key={current.id} runId={current.id} config={config} ready={ready}/>}
    </div>
  )
}
