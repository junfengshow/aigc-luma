import { Clock3, GitBranch, Image as ImageIcon, LayoutDashboard, Settings } from 'lucide-react'
import type { Config } from '../lib/config'

export type AppView = 'workbench' | 'history' | 'images'

interface Props {
  view: AppView
  config: Config | null
  modelReady: boolean
  selectedModel?: string
  setView: (view: AppView) => void
  onSettings: () => void
}

export function Sidebar({ view, config, modelReady, selectedModel, setView, onSettings }: Props) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark"><GitBranch size={23} strokeWidth={2.3}/></div>
        <div><strong>GEO Studio</strong><span>内容工作台</span></div>
      </div>
      <nav aria-label="主导航">
        <button type="button" aria-current={view === 'workbench' ? 'page' : undefined}
          onClick={() => setView('workbench')}><LayoutDashboard size={19}/> 工作台</button>
        <button type="button" aria-current={view === 'images' ? 'page' : undefined}
          onClick={() => setView('images')}><ImageIcon size={19}/> 图片工作台</button>
        <button type="button" aria-current={view === 'history' ? 'page' : undefined}
          onClick={() => setView('history')}><Clock3 size={19}/> 运行历史</button>
      </nav>
      <div className="sidebar-mode">
        <span className={modelReady ? 'connected' : ''}/>
        <div className="sidebar-status">
          <strong>{config?.mode === 'live' ? (modelReady ? '在线模型' : '待填写 API Key') : config ? '本地模式' : '连接服务'}</strong>
          <small>{selectedModel ?? config?.model ?? 'GEO Workflow'}</small>
        </div>
        {config && (
          <button type="button" className="settings-trigger" aria-haspopup="dialog"
            aria-label="设置" title="设置" onClick={onSettings}>
            <Settings size={16}/> <span>设置</span>
          </button>
        )}
      </div>
    </aside>
  )
}
