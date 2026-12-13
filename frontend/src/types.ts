export interface SchemaProperty {
  type?: string
  title?: string
  description?: string
  default?: any
  enum?: string[]
  anyOf?: Array<{ type?: string }>
  minimum?: number
  exclusiveMinimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
}

export interface MCPTool {
  name: string
  description: string
  inputSchema: {
    type?: string
    properties?: Record<string, SchemaProperty>
    required?: string[]
  }
}

export interface ExecutionStep {
  step: number
  name: string
  description: string
  timestamp: string
  data?: any
}

export interface ExecutionRecord {
  execution_id: string
  request_id: number
  tool_name: string
  arguments: Record<string, any>
  user_request: string
  intent: string
  mode: string
  timestamp: string
  duration_ms: number
  status: 'success' | 'error' | 'pending'
  error_type?: string
  error_message?: string
  jsonrpc_request: Record<string, any>
  jsonrpc_response: Record<string, any>
  parsed_result?: any
  steps: ExecutionStep[]
}

export interface PendingApproval {
  approval_id: string
  session_id: string
  tool_name: string
  arguments: Record<string, any>
  args_digest: string
  mode: string
  user_request: string
  intent: string
  reasoning: string
  status: 'pending' | 'executing' | 'executed' | 'failed' | 'rejected' | 'expired'
  decision_reason?: string
  created_at: string
  expires_at: string
  execution?: ExecutionRecord | null
}

export interface DashboardMetrics {
  total_executions: number
  successful_executions: number
  failed_executions: number
  avg_latency_ms: number
  registered_tools_count: number
  server_connected: boolean
  server_pid_status?: string
  reconnect_count?: number
  uptime_seconds: number
  total_tasks: number
  completed_tasks: number
  pending_tasks: number
  total_projects: number
  active_mode: string
  llm_provider?: string
  llm_configured: boolean
  llm_api_key_set?: boolean
  llm_model: string
  allow_demo_reset?: boolean
}

export interface ChatResponsePayload {
  status: string
  session_id: string
  response: string
  mode: string
  tool_name?: string | null
  arguments?: Record<string, any>
  reasoning?: string
  execution?: ExecutionRecord | null
  all_executions?: ExecutionRecord[]
  is_mutation?: boolean
  pending_approval?: PendingApproval | null
  approval?: PendingApproval | null
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: string
  mode?: string
  status?: string
  tool_name?: string | null
  arguments?: Record<string, any>
  execution?: ExecutionRecord | null
  all_executions?: ExecutionRecord[]
  pending_approval?: PendingApproval | null
}

export interface TableColumn {
  cid: number
  name: string
  type: string
  notnull: boolean
  dflt_value: any
  pk: boolean
}

export interface TableForeignKey {
  id: number
  table: string
  from: string
  to: string
  on_delete: string
}

export interface TableMeta {
  name: string
  count: number
  columns: TableColumn[]
  foreign_keys: TableForeignKey[]
}

export interface DatabaseOverview {
  tables: Record<string, TableMeta>
  db_path: string
}

export interface SettingsData {
  mode: string
  llm_provider: string
  llm_model: string
  llm_base_url: string
  llm_api_key_set: boolean
  llm_endpoint_configured?: boolean
  credential_status: 'configured' | 'not_set'
  allow_demo_reset: boolean
  admin_auth_required_for_mutations: boolean
}
