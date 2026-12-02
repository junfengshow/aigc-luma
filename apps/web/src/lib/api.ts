export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, init)
  } catch {
    throw new Error('连接工作流服务失败。')
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail: unknown = data?.detail
    if (typeof detail === 'string') throw new Error(detail)
    if (Array.isArray(detail)) {
      throw new Error(detail.map((item) => `${item.loc?.slice(1).join('.') || '输入'} · ${item.msg}`).join('；'))
    }
    throw new Error(`工作流服务请求失败（${response.status}）。`)
  }
  return response.json() as Promise<T>
}
