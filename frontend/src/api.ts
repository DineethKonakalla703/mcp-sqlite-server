import {
  ChatResponsePayload,
  DashboardMetrics,
  DatabaseOverview,
  ExecutionRecord,
  MCPTool,
  PendingApproval,
  SettingsData,
} from './types'

const BASE_URL = ''

export function getSessionId(): string {
  const key = 'mcp_playground_session_id'
  try {
    let existing = window.sessionStorage.getItem(key)
    if (!existing) {
      existing =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? `sess_${crypto.randomUUID().replace(/-/g, '').slice(0, 12)}`
          : `sess_${Math.random().toString(36).slice(2, 14)}`
      window.sessionStorage.setItem(key, existing)
    }
    return existing
  } catch {
    return 'sess_browser_default'
  }
}

async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json()
    if (body?.detail) {
      return typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    }
  } catch {
    // Ignore non-JSON body
  }
  return fallback
}

export async function fetchHealth(): Promise<any> {
  const res = await fetch(`${BASE_URL}/api/system/health`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch health'))
  return res.json()
}

export async function fetchMetrics(): Promise<DashboardMetrics> {
  const res = await fetch(`${BASE_URL}/api/system/metrics`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch metrics'))
  return res.json()
}

export async function fetchTools(): Promise<{ tools: MCPTool[]; count: number }> {
  const res = await fetch(`${BASE_URL}/api/tools`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch tools'))
  return res.json()
}

export async function executeToolManual(
  tool_name: string,
  arguments_obj: Record<string, any>
): Promise<{
  execution: ExecutionRecord | null
  result: any
  status: string
  duration_ms: number
  session_id: string
  is_mutation?: boolean
  pending_approval?: PendingApproval | null
}> {
  const session_id = getSessionId()
  const res = await fetch(`${BASE_URL}/api/tools/execute`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Session-Id': session_id,
    },
    body: JSON.stringify({ tool_name, arguments: arguments_obj, session_id }),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to execute tool'))
  return res.json()
}

export async function sendChatMessage(
  message: string,
  mode?: string,
  conversation_history?: any[]
): Promise<ChatResponsePayload> {
  const session_id = getSessionId()
  const res = await fetch(`${BASE_URL}/api/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Session-Id': session_id,
    },
    body: JSON.stringify({ message, mode, conversation_history, session_id }),
  })
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, 'Failed to process chat message'))
  }
  return res.json()
}

export async function approvePendingWrite(
  approval_id: string,
  expected_args_digest?: string
): Promise<ChatResponsePayload & { result?: any; duration_ms?: number }> {
  const session_id = getSessionId()
  const res = await fetch(`${BASE_URL}/api/approvals/${approval_id}/approve`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Session-Id': session_id,
    },
    body: JSON.stringify({ session_id, expected_args_digest }),
  })
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, 'Failed to approve write operation'))
  }
  return res.json()
}

export async function rejectPendingWrite(
  approval_id: string,
  reason?: string
): Promise<ChatResponsePayload> {
  const session_id = getSessionId()
  const res = await fetch(`${BASE_URL}/api/approvals/${approval_id}/reject`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Session-Id': session_id,
    },
    body: JSON.stringify({ session_id, reason }),
  })
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, 'Failed to reject write operation'))
  }
  return res.json()
}

export async function fetchExecutions(limit = 50): Promise<{ executions: ExecutionRecord[]; count: number }> {
  const res = await fetch(`${BASE_URL}/api/inspector/executions?limit=${limit}`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch execution history'))
  return res.json()
}

export async function fetchExecutionById(id: string): Promise<{ execution: ExecutionRecord }> {
  const res = await fetch(`${BASE_URL}/api/inspector/executions/${id}`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch execution detail'))
  return res.json()
}

export async function fetchDatabaseOverview(): Promise<DatabaseOverview> {
  const res = await fetch(`${BASE_URL}/api/database/overview`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch database overview'))
  return res.json()
}

export async function fetchTableRecords(
  table_name: string,
  limit = 25,
  offset = 0,
  search?: string
): Promise<{ table: string; total: number; limit: number; offset: number; rows: any[] }> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (search) params.append('search', search)
  const res = await fetch(`${BASE_URL}/api/database/tables/${table_name}?${params.toString()}`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch table records'))
  return res.json()
}

export async function fetchSettings(): Promise<SettingsData> {
  const res = await fetch(`${BASE_URL}/api/system/settings`)
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch settings'))
  return res.json()
}

export async function updateSettings(
  settings: Partial<SettingsData> & { llm_api_key?: string }
): Promise<any> {
  const res = await fetch(`${BASE_URL}/api/system/settings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to update settings'))
  return res.json()
}

export async function resetDemoDatabase(): Promise<any> {
  const res = await fetch(`${BASE_URL}/api/system/reset-demo-data`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: true }),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to reset demo data'))
  return res.json()
}
