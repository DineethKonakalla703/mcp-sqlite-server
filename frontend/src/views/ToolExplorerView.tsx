import React, { useState } from 'react'
import {
  CheckCircle2,
  Clock,
  Play,
  SearchCode,
  ShieldAlert,
  Terminal,
  XCircle,
} from 'lucide-react'
import { ExecutionRecord, MCPTool, PendingApproval, SchemaProperty } from '../types'
import { approvePendingWrite, executeToolManual, rejectPendingWrite } from '../api'

interface ToolExplorerViewProps {
  tools: MCPTool[]
  onInspectExecution: (exec: ExecutionRecord) => void
  onToolExecuted: () => void
}

function resolveSchemaType(schema?: SchemaProperty): string {
  if (!schema) return 'string'
  if (schema.type) return schema.type
  if (Array.isArray(schema.anyOf)) {
    const nonNull = schema.anyOf.find((entry) => entry.type && entry.type !== 'null')
    if (nonNull?.type) return nonNull.type
  }
  return 'string'
}

export const ToolExplorerView: React.FC<ToolExplorerViewProps> = ({
  tools,
  onInspectExecution,
  onToolExecuted,
}) => {
  const [selectedToolName, setSelectedToolName] = useState<string>(
    tools[0]?.name || 'list_tasks'
  )
  const [formValues, setFormValues] = useState<Record<string, any>>({})
  const [isExecuting, setIsExecuting] = useState(false)
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null)
  const [lastExecution, setLastExecution] = useState<ExecutionRecord | null>(null)
  const [statusNote, setStatusNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const selectedTool = tools.find((t) => t.name === selectedToolName) || tools[0]

  const handleSelectTool = (name: string) => {
    setSelectedToolName(name)
    setFormValues({})
    setPendingApproval(null)
    setLastExecution(null)
    setStatusNote(null)
    setError(null)
  }

  const handleInputChange = (field: string, val: any) => {
    setFormValues((prev) => ({ ...prev, [field]: val }))
  }

  const handleExecute = async () => {
    if (!selectedTool) return
    setIsExecuting(true)
    setError(null)
    setStatusNote(null)
    setPendingApproval(null)

    const cleanedArgs: Record<string, any> = {}
    const props = selectedTool.inputSchema?.properties || {}
    for (const [key, prop] of Object.entries(props)) {
      const val = formValues[key]
      if (val !== undefined && val !== '') {
        const resolvedType = resolveSchemaType(prop)
        if (resolvedType === 'integer' || resolvedType === 'number') {
          const num = Number(val)
          if (!isNaN(num)) cleanedArgs[key] = num
        } else {
          cleanedArgs[key] = val
        }
      }
    }

    try {
      const res = await executeToolManual(selectedTool.name, cleanedArgs)
      if (res.status === 'awaiting_approval' && res.pending_approval) {
        setPendingApproval(res.pending_approval)
        setLastExecution(null)
      } else {
        setLastExecution(res.execution)
        onToolExecuted()
      }
    } catch (err: any) {
      setError(err.message || 'Execution failed')
    } finally {
      setIsExecuting(false)
    }
  }

  const handleDecision = async (approve: boolean) => {
    if (!pendingApproval) return
    setIsExecuting(true)
    setError(null)
    try {
      const res = approve
        ? await approvePendingWrite(pendingApproval.approval_id, pendingApproval.args_digest)
        : await rejectPendingWrite(pendingApproval.approval_id, 'Rejected in Tool Explorer')

      setPendingApproval(null)
      if (approve && res.execution) {
        setLastExecution(res.execution)
        setStatusNote(`Write operation '${res.tool_name}' approved and executed.`)
      } else {
        setStatusNote(res.response || 'Protected write operation rejected.')
      }
      onToolExecuted()
    } catch (err: any) {
      setError(err.message || 'Approval decision failed')
    } finally {
      setIsExecuting(false)
    }
  }

  const properties = selectedTool?.inputSchema?.properties || {}
  const requiredFields = selectedTool?.inputSchema?.required || []

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 h-[calc(100vh-8.5rem)]">
      {/* Tool Sidebar List */}
      <div className="lg:col-span-4 bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-col overflow-hidden shadow-xl">
        <div className="pb-3 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <Terminal className="w-4 h-4 text-indigo-400" />
            <h3 className="text-xs font-semibold text-white">Registered Tools</h3>
          </div>
          <span className="text-[10px] font-mono bg-indigo-950 text-indigo-300 px-2 py-0.5 rounded border border-indigo-800/50">
            {tools.length} Available
          </span>
        </div>

        <div className="flex-1 overflow-y-auto mt-3 space-y-2 pr-1">
          {tools.map((tool) => {
            const isSelected = tool.name === selectedToolName
            const isMutation = ['create_task', 'update_task_status'].includes(tool.name)
            return (
              <button
                key={tool.name}
                onClick={() => handleSelectTool(tool.name)}
                className={`w-full text-left p-3 rounded-lg border transition-all ${
                  isSelected
                    ? 'bg-indigo-600/15 border-indigo-500/50 shadow-md'
                    : 'bg-slate-950/60 border-slate-800/80 hover:bg-slate-800/40 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span
                    className={`font-mono text-xs font-semibold ${
                      isSelected ? 'text-indigo-300' : 'text-slate-200'
                    }`}
                  >
                    {tool.name}
                  </span>
                  <span
                    className={`text-[9px] px-1.5 py-0.5 rounded font-mono ${
                      isMutation
                        ? 'bg-amber-950 text-amber-400 border border-amber-800/40'
                        : 'bg-emerald-950 text-emerald-400 border border-emerald-800/40'
                    }`}
                  >
                    {isMutation ? 'PROTECTED WRITE' : 'READ QUERY'}
                  </span>
                </div>
                <p className="text-[11px] text-slate-400 mt-1 line-clamp-2 leading-relaxed">
                  {tool.description}
                </p>
              </button>
            )
          })}
        </div>
      </div>

      {/* Main Execution Workspace */}
      <div className="lg:col-span-8 bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col overflow-hidden shadow-xl">
        {selectedTool && (
          <div className="flex-1 flex flex-col overflow-y-auto space-y-5 pr-1">
            <div className="border-b border-slate-800 pb-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-bold font-mono text-white flex items-center space-x-2">
                  <span>{selectedTool.name}</span>
                </h2>
                <button
                  onClick={handleExecute}
                  disabled={isExecuting}
                  className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-md shadow-indigo-600/30 transition-all disabled:opacity-50"
                >
                  <Play className={`w-3.5 h-3.5 ${isExecuting ? 'animate-spin' : ''}`} />
                  <span>{isExecuting ? 'Executing...' : 'Execute Tool'}</span>
                </button>
              </div>
              <p className="text-xs text-slate-300 mt-1.5 leading-relaxed">
                {selectedTool.description}
              </p>
            </div>

            {/* Parameter Input Form */}
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-4">
              <div className="text-xs font-semibold text-slate-300 flex items-center justify-between">
                <span>Input Parameters (MCP JSON Schema)</span>
                <span className="text-[10px] text-slate-500 font-mono">
                  {Object.keys(properties).length} parameters
                </span>
              </div>

              {Object.keys(properties).length === 0 ? (
                <div className="text-xs text-slate-500 py-3 italic">
                  This tool does not accept any arguments. Click "Execute Tool" to run it directly.
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {Object.entries(properties).map(([fieldName, fieldSchema]) => {
                    const isRequired = requiredFields.includes(fieldName)
                    const resolvedType = resolveSchemaType(fieldSchema)
                    const val = formValues[fieldName] ?? ''

                    return (
                      <div key={fieldName} className="space-y-1">
                        <label
                          htmlFor={`param-${selectedTool.name}-${fieldName}`}
                          className="flex items-center justify-between text-[11px] font-mono"
                        >
                          <span className="text-slate-300 font-medium">
                            {fieldName}
                            {isRequired && <span className="text-rose-400 ml-1">*</span>}
                          </span>
                          <span className="text-slate-500 text-[10px]">
                            {resolvedType}
                            {isRequired ? ' (required)' : ''}
                          </span>
                        </label>

                        {fieldSchema.enum ? (
                          <select
                            id={`param-${selectedTool.name}-${fieldName}`}
                            name={fieldName}
                            value={val}
                            onChange={(e) => handleInputChange(fieldName, e.target.value)}
                            className="w-full bg-slate-900 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500"
                          >
                            <option value="">(None / Default)</option>
                            {fieldSchema.enum.map((opt) => (
                              <option key={opt} value={opt}>
                                {opt}
                              </option>
                            ))}
                          </select>
                        ) : resolvedType === 'integer' || resolvedType === 'number' ? (
                          <input
                            id={`param-${selectedTool.name}-${fieldName}`}
                            name={fieldName}
                            type="number"
                            value={val}
                            placeholder={fieldSchema.default !== undefined ? String(fieldSchema.default) : ''}
                            onChange={(e) => handleInputChange(fieldName, e.target.value)}
                            className="w-full bg-slate-900 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500"
                          />
                        ) : (
                          <input
                            id={`param-${selectedTool.name}-${fieldName}`}
                            name={fieldName}
                            type="text"
                            value={val}
                            placeholder={fieldSchema.description || `Enter ${fieldName}`}
                            onChange={(e) => handleInputChange(fieldName, e.target.value)}
                            className="w-full bg-slate-900 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500"
                          />
                        )}

                        {fieldSchema.description && (
                          <p className="text-[10px] text-slate-500 leading-tight">
                            {fieldSchema.description}
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Pending Write Approval Prompt */}
            {pendingApproval && (
              <div className="p-4 rounded-xl bg-amber-950/30 border border-amber-700/60 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center space-x-2 text-amber-300 text-xs font-semibold">
                    <ShieldAlert className="w-4 h-4 text-amber-400" />
                    <span>Protected Write Confirmation Required</span>
                  </div>
                  <span className="text-[10px] font-mono text-amber-400/80">
                    {pendingApproval.approval_id}
                  </span>
                </div>
                <p className="text-xs text-slate-300">
                  Review proposed arguments before committing to SQLite:
                </p>
                <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-[11px] font-mono text-slate-200 overflow-x-auto">
                  {JSON.stringify(pendingApproval.arguments, null, 2)}
                </pre>
                <div className="flex items-center space-x-2">
                  <button
                    type="button"
                    disabled={isExecuting}
                    onClick={() => handleDecision(true)}
                    className="inline-flex items-center space-x-1.5 px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Approve &amp; Execute Write</span>
                  </button>
                  <button
                    type="button"
                    disabled={isExecuting}
                    onClick={() => handleDecision(false)}
                    className="inline-flex items-center space-x-1.5 px-4 py-1.5 rounded-lg bg-rose-900/70 hover:bg-rose-800 text-rose-100 text-xs font-semibold border border-rose-700/60 transition-colors disabled:opacity-50"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>Reject</span>
                  </button>
                </div>
              </div>
            )}

            {statusNote && (
              <div className="p-3 bg-indigo-950/50 border border-indigo-800/70 rounded-xl text-indigo-200 text-xs">
                {statusNote}
              </div>
            )}

            {/* Execution Output Panel */}
            {lastExecution && (
              <div className="bg-slate-950 rounded-xl border border-slate-800 p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-slate-800/80 pb-2.5">
                  <div className="flex items-center space-x-2">
                    {lastExecution.status === 'success' ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                    ) : (
                      <XCircle className="w-4 h-4 text-rose-400" />
                    )}
                    <span className="text-xs font-semibold text-white">Execution Result</span>
                    <span className="text-[10px] font-mono text-slate-400 flex items-center space-x-1">
                      <Clock className="w-3 h-3 text-slate-500" />
                      <span>{lastExecution.duration_ms}ms</span>
                    </span>
                  </div>

                  <button
                    onClick={() => onInspectExecution(lastExecution)}
                    className="inline-flex items-center space-x-1.5 px-2.5 py-1 rounded bg-emerald-950 hover:bg-emerald-900 text-emerald-400 text-[11px] font-medium border border-emerald-800/50 transition-colors"
                  >
                    <SearchCode className="w-3.5 h-3.5" />
                    <span>View in Inspector</span>
                  </button>
                </div>

                <div className="bg-slate-900 p-3 rounded-lg overflow-x-auto border border-slate-800/80">
                  <pre className="text-[11px] font-mono text-slate-200">
                    {JSON.stringify(lastExecution.parsed_result, null, 2)}
                  </pre>
                </div>
              </div>
            )}

            {error && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-xl text-rose-300 text-xs">
                {error}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
