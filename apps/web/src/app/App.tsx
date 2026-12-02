import { useState } from 'react'
import { CircleAlert } from 'lucide-react'
import { ProductInput } from '../features/content/ProductInput'
import type { UploadedProduct } from '../features/content/ProductInput'
import { ProgressPanel } from '../features/content/ProgressPanel'
import { Results } from '../features/content/Results'
import { RunHistory } from '../features/content/RunHistory'
import { useWorkflowRuns } from '../features/content/useWorkflowRuns'
import type { Scenario } from '../features/content/types'
import { ImageWorkspace } from '../features/images/ImageWorkspace'
import { ModelSettings } from '../features/settings/ModelSettings'
import type { SettingsTarget } from '../features/settings/ModelSettings'
import { useSavedModelSettings } from '../features/settings/useSavedModelSettings'
import { Sidebar } from './Sidebar'
import type { AppView } from './Sidebar'

const pageCopy = {
  workbench: { title: 'GEO 内容工作台', description: '从商品 JSON 生成英文选购指南与产品详情页。' },
  images: { title: '图片工作台', description: '为已通过质检的内容制作商品详情图和 Blog 横幅。' },
  history: { title: '运行历史', description: '查看已保存的成稿、Agent 记录和质检结果。' },
}

export default function App() {
  const [view, setView] = useState<AppView>('workbench')
  const [selected, setSelected] = useState('luma')
  const [upload, setUpload] = useState<UploadedProduct | null>(null)
  const [scenario, setScenario] = useState<Scenario>('normal')
  const [formError, setFormError] = useState('')
  const [settingsTarget, setSettingsTarget] = useState<SettingsTarget | null>(null)
  const { config, datasets, run, history, busy, loading, connectionError, load, startRun, openRun } = useWorkflowRuns()
  const [storedSettings, setStoredSettings] = useSavedModelSettings(config?.credential_scope)
  const [imageSettings, setImageSettings] = useSavedModelSettings(config?.image?.credential_scope)

  const product = selected === 'upload' ? upload?.data : datasets.find((item) => item.id === selected)?.input
  const selectedModel = storedSettings.model && Object.hasOwn(config?.model_options ?? {}, storedSettings.model)
    ? storedSettings.model : undefined
  const modelReady = Boolean(config && (config.ready || storedSettings.key))
  const page = pageCopy[view]

  async function start() {
    if (busy || !product || !config || !modelReady) return
    setFormError('')
    try {
      const source = selected === 'upload' ? { product_json: product } : { dataset: selected }
      await startRun(source, scenario, selectedModel)
    } catch (error) {
      setFormError((error as Error).message)
    }
  }

  async function showRun(id: string) {
    if (await openRun(id)) setView('workbench')
  }

  return (
    <div className="shell">
      <Sidebar view={view} config={config} modelReady={modelReady} selectedModel={selectedModel} setView={setView}
        onSettings={() => setSettingsTarget(view === 'images' || config?.mode === 'demo' ? 'image' : 'text')}/>
      <main className="workspace">
        <header className="page-heading">
          <div><h1>{page.title}</h1><p>{page.description}</p></div>
        </header>
        {connectionError && <div className="notice error connection" role="alert">
          <CircleAlert size={18}/><span>{connectionError}</span>
          {!loading && <button type="button" className="button secondary small" onClick={() => void load()}>重新连接</button>}
        </div>}
        {view === 'workbench' ? <>
          <div className="work-grid">
            <ProductInput datasets={datasets} selected={selected} upload={upload} product={product}
              scenario={scenario} formError={formError} busy={busy} modelReady={modelReady}
              localMode={config?.mode === 'demo'} onScenario={setScenario} onError={setFormError}
              onSelect={(id) => { setSelected(id); setFormError('') }}
              onUpload={(file) => { setUpload(file); setSelected('upload') }} onStart={() => void start()}/>
            <ProgressPanel run={run}/>
          </div>
          <Results key={run?.id || 'empty'} run={run}/>
        </> : view === 'images' ? (
          config?.image && <ImageWorkspace runs={history} config={config.image}
            ready={config.image.ready || Boolean(imageSettings.key)} onSettings={() => setSettingsTarget('image')}/>
        ) : (
          <RunHistory history={history} onWorkbench={() => setView('workbench')} onOpen={(id) => void showRun(id)}/>
        )}
      </main>
      {settingsTarget && config && (
        <ModelSettings config={config} target={settingsTarget} model={selectedModel ?? config.model}
          onClose={() => setSettingsTarget(null)} onSave={(target, settings) => {
            if (target === 'image') setImageSettings(settings)
            else {
              setStoredSettings(settings)
              setFormError('')
            }
            setSettingsTarget(null)
          }}/>
      )}
    </div>
  )
}
