import { ArrowRight, ChevronRight, Clock3 } from 'lucide-react'
import { scenarioLabels, statusLabels } from './types'
import type { RunSummary } from './types'

interface Props {
  history: RunSummary[]
  onWorkbench: () => void
  onOpen: (id: string) => void
}

export function RunHistory({ history, onWorkbench, onOpen }: Props) {
  return (
    <section className="card history" aria-label="运行历史">
      {history.length === 0 ? <div className="result-empty">
        <span className="empty-icon"><Clock3 size={26}/></span><strong>暂无运行记录</strong>
        <button className="button primary" type="button" onClick={onWorkbench}>前往工作台 <ArrowRight size={16}/></button>
      </div> : history.map((item) => (
        <button className="history-row" type="button" key={item.id} onClick={() => onOpen(item.id)}>
          <div><strong>{item.dataset}</strong><small>{scenarioLabels[item.scenario]} · {new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</small></div>
          <span className={`status-pill ${item.status}`}><span/>{statusLabels[item.status]}</span>
          <ChevronRight size={18}/>
        </button>
      ))}
    </section>
  )
}
