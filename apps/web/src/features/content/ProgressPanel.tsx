import { Activity, Check, CircleDot, LoaderCircle } from 'lucide-react'
import { stageLabels, statusLabels } from './types'
import type { Run, Stage } from './types'

const stages = Object.keys(stageLabels) as Stage[]

export function ProgressPanel({ run }: { run: Run | null }) {
  const activity = run?.progress.at(-1)
  const active = activity ? stages.indexOf(activity.stage) : -1
  const status = run?.status
  const ended = status === 'completed' || status === 'blocked' || status === 'failed'
  return (
    <section className="card progress-card" aria-label="工作流进度">
      <div className="card-heading">
        <h2><Activity size={19}/> 工作流进度</h2>
        <span className={`status-pill ${status || 'idle'}`}><span/>{status ? statusLabels[status] : '未运行'}</span>
      </div>
      <ol className="steps">
        {stages.map((stage, index) => {
          const done = status === 'completed' || index < active
          const current = index === active && !done
          return (
            <li key={stage} className={done ? 'done' : current ? 'current' : ''}>
              <span className="step-dot">
                {done ? <Check size={14} strokeWidth={2.5}/> : current && !ended ? <LoaderCircle size={13} className="spin"/> : <span/>}
              </span>
              <span>{stageLabels[stage]}</span>
            </li>
          )
        })}
      </ol>
      <div className="progress-note" aria-live="polite">
        <CircleDot size={14} />
        {status === 'completed' ? '全部阶段已完成'
          : status === 'blocked' ? `本次运行已结束，${run?.result?.issues.length ?? 0} 项问题未通过核查`
          : activity?.message || '运行后将在这里显示当前阶段'}
      </div>
      {run?.error && <p className="notice error">{run.error}</p>}
    </section>
  )
}
