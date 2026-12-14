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

let activeCsrfToken = ''
let activeAdminToken = ''
let sessionInitPromise: Promise<string> | null = null

export function setAdminToken(token: string): void {
  activeAdminToken = token.trim()
}

export function getAdminToken(): string {
  return activeAdminToken
}

function getAdminHeaders(): Record<string, string> {
  return activeAdminToken ? { 'X-Admin-Token': activeAdminToken } : {}
}

export async function ensureSession(): Promise<string> {
  if (activeCsrfToken) return activeCsrfToken
  if (!sessionInitPromise) {
    sessionInitPromise = fetch(`${BASE_URL}/api/system/session`, {
      method: 'POST',
      credentials: 'same-origin',
    })
      .then(async (res) => {
        if (!res.ok) throw new Error('Failed to initialize server session')
        const data = await res.json()
        activeCsrfToken = data.csrf_token || ''
        return activeCsrfToken
      })
      .finally(() => {
        sessionInitPromise = null
      })
  }
  return sessionInitPromise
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
  const res = await fetch(`${BASE_URL}/api/system/health`, { credentials: 'same-origin' })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch health'))
  return res.json()
}

export async function fetchMetrics(adminToken?: string): Promise<DashboardMetrics> {
  const tok = (adminToken ?? activeAdminToken).trim()
  const res = await fetch(`${BASE_URL}/api/system/metrics`, {
    credentials: 'same-origin',
    headers: tok ? { 'X-Admin-Token': tok } : {},
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch metrics'))
  return res.json()
}

export async function fetchTools(): Promise<{ tools: MCPTool[]; count: number }> {
  const res = await fetch(`${BASE_URL}/api/tools`, { credentials: 'same-origin' })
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
  const csrf = await ensureSession()
  const res = await fetch(`${BASE_URL}/api/tools/execute`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf,
    },
    body: JSON.stringify({ tool_name, arguments: arguments_obj }),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to execute tool'))
  return res.json()
}

export async function sendChatMessage(
  message: string,
  mode?: string,
  conversation_history?: any[]
): Promise<ChatResponsePayload> {
  const csrf = await ensureSession()
  const res = await fetch(`${BASE_URL}/api/chat`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf,
    },
    body: JSON.stringify({ message, mode, conversation_history }),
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
  const csrf = await ensureSession()
  const res = await fetch(`${BASE_URL}/api/approvals/${approval_id}/approve`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf,
    },
    body: JSON.stringify({ expected_args_digest }),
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
  const csrf = await ensureSession()
  const res = await fetch(`${BASE_URL}/api/approvals/${approval_id}/reject`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': csrf,
    },
    body: JSON.stringify({ reason }),
  })
  if (!res.ok) {
    throw new Error(await parseErrorDetail(res, 'Failed to reject write operation'))
  }
  return res.json()
}

export async function fetchExecutions(limit = 50): Promise<{ executions: ExecutionRecord[]; count: number }> {
  const res = await fetch(`${BASE_URL}/api/inspector/executions?limit=${limit}`, {
    credentials: 'same-origin',
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch execution history'))
  return res.json()
}

export async function fetchExecutionById(id: string): Promise<{ execution: ExecutionRecord }> {
  const res = await fetch(`${BASE_URL}/api/inspector/executions/${id}`, {
    credentials: 'same-origin',
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch execution detail'))
  return res.json()
}

export async function fetchDatabaseOverview(adminToken?: string): Promise<DatabaseOverview> {
  const tok = (adminToken ?? activeAdminToken).trim()
  const res = await fetch(`${BASE_URL}/api/database/overview`, {
    credentials: 'same-origin',
    headers: tok ? { 'X-Admin-Token': tok } : {},
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch database overview'))
  return res.json()
}

export async function fetchTableRecords(
  table_name: string,
  limit = 25,
  offset = 0,
  search?: string,
  adminToken?: string
): Promise<{ table: string; total: number; limit: number; offset: number; rows: any[] }> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (search) params.append('search', search)
  const tok = (adminToken ?? activeAdminToken).trim()
  const res = await fetch(`${BASE_URL}/api/database/tables/${table_name}?${params.toString()}`, {
    credentials: 'same-origin',
    headers: tok ? { 'X-Admin-Token': tok } : {},
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch table records'))
  return res.json()
}

export async function fetchSettings(adminToken?: string): Promise<SettingsData> {
  const tok = (adminToken ?? activeAdminToken).trim()
  const res = await fetch(`${BASE_URL}/api/system/settings`, {
    credentials: 'same-origin',
    headers: tok ? { 'X-Admin-Token': tok } : getAdminHeaders(),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to fetch settings'))
  return res.json()
}

export async function updateSettings(
  settings: Partial<SettingsData> & { llm_api_key?: string },
  adminToken: string
): Promise<any> {
  const res = await fetch(`${BASE_URL}/api/system/settings`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-Admin-Token': adminToken,
    },
    body: JSON.stringify(settings),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to update settings'))
  return res.json()
}

export async function resetDemoDatabase(adminToken: string): Promise<any> {
  const res = await fetch(`${BASE_URL}/api/system/reset-demo-data`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'X-Admin-Token': adminToken,
    },
    body: JSON.stringify({ confirm: true }),
  })
  if (!res.ok) throw new Error(await parseErrorDetail(res, 'Failed to reset demo data'))
  return res.json()
}
