import { useEffect, useState } from 'react'
import { request } from '../../lib/api'
import type { Config } from '../../lib/config'
import { readModelSettings } from '../settings/storage'
import type { Dataset, ProductJson, Run, RunSummary, Scenario } from './types'

type RunSource = { dataset: string } | { product_json: ProductJson }

export function useWorkflowRuns() {
  const [config, setConfig] = useState<Config | null>(null)
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [run, setRun] = useState<Run | null>(null)
  const [history, setHistory] = useState<RunSummary[]>([])
  const [connectionError, setConnectionError] = useState('')
  const [starting, setStarting] = useState(false)
  const [loading, setLoading] = useState(true)
  const busy = starting || run?.status === 'queued' || run?.status === 'running'

  async function load() {
    setLoading(true)
    try {
      const [settings, samples, recent] = await Promise.all([
        request<Config>('/config'), request<Dataset[]>('/datasets'), request<RunSummary[]>('/runs'),
      ])
      setConfig(settings)
      setDatasets(samples)
      setHistory(recent)
      setConnectionError('')
    } catch (error) {
      setConnectionError((error as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  useEffect(() => {
    if (!run || (run.status !== 'queued' && run.status !== 'running')) return
    let timer: number
    let stopped = false
    const id = run.id

    async function poll() {
      try {
        const update = await request<Run>(`/runs/${id}`)
        if (stopped) return
        setRun(update)
        setConnectionError('')
        if (update.status !== 'queued' && update.status !== 'running') {
          setHistory(await request<RunSummary[]>('/runs'))
          return
        }
      } catch (error) {
        if (!stopped) setConnectionError((error as Error).message)
      }
      if (!stopped) timer = window.setTimeout(poll, 850)
    }

    // 当前运行完成或切换到历史记录时，取消这条轮询。
    timer = window.setTimeout(poll, 400)
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [run?.id, run?.status])

  async function startRun(source: RunSource, scenario: Scenario, model?: string) {
    if (busy || !config) return
    setStarting(true)
    try {
      const headers = new Headers({ 'Content-Type': 'application/json' })
      // 发起请求时读取最新保存的 Key，只随本次请求发送。
      const key = config.mode === 'live' ? readModelSettings(config.credential_scope).key : undefined
      if (key) {
        headers.set('X-Model-API-Key', key)
        headers.set('X-Model-Credential-Scope', config.credential_scope)
      }
      const created = await request<Run>('/runs', {
        method: 'POST', headers, body: JSON.stringify({ ...source, scenario, model }),
      })
      setRun(created)
      setHistory((current) => [created, ...current])
    } finally {
      setStarting(false)
    }
  }

  async function openRun(id: string) {
    try {
      setRun(await request<Run>(`/runs/${id}`))
      setConnectionError('')
      return true
    } catch (error) {
      setConnectionError((error as Error).message)
      return false
    }
  }

  return { config, datasets, run, history, busy, loading, connectionError, load, startRun, openRun }
}
