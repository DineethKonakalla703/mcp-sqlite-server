import React, { useState } from 'react'
import {
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Layers,
  SearchCode,
  Terminal,
  XCircle,
} from 'lucide-react'
import { ExecutionRecord } from '../types'

interface ExecutionInspectorViewProps {
  currentExecution: ExecutionRecord | null
  executionHistory: ExecutionRecord[]
  onSelectExecution: (exec: ExecutionRecord) => void
}

export const ExecutionInspectorView: React.FC<ExecutionInspectorViewProps> = ({
  currentExecution,
  executionHistory,
  onSelectExecution,
}) => {
  const [activeTab, setActiveTab] = useState<'timeline' | 'request' | 'response' | 'parsed'>('timeline')
  const [copied, setCopied] = useState<string | null>(null)

  const copyToClipboard = (text: string, label: string) => {
    navigator.clipboard.writeText(text)
    setCopied(label)
    setTimeout(() => setCopied(null), 2000)
  }

  if (!currentExecution) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-12 text-center flex flex-col items-center justify-center space-y-3">
        <SearchCode className="w-12 h-12 text-slate-600 animate-pulse" />
        <h3 className="text-base font-semibold text-white">No Execution Selected</h3>
        <p className="text-xs text-slate-400 max-w-md">
          Execute a query in the <span className="text-indigo-400 font-semibold">AI Chat</span> or test a tool in the{' '}
          <span className="text-indigo-400 font-semibold">Tool Explorer</span> to inspect real-time JSON-RPC 2.0 protocol telemetry.
        </p>
      </div>
    )
  }

  const reqJsonStr = JSON.stringify(currentExecution.jsonrpc_request, null, 2)
  const respJsonStr = JSON.stringify(currentExecution.jsonrpc_response, null, 2)
  const parsedJsonStr = JSON.stringify(currentExecution.parsed_result, null, 2)

  return (
    <div className="space-y-5">
      {/* Top Bar: Selector & Execution Meta */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4 shadow-xl">
        <div className="flex items-center space-x-3">
          <div className="p-2.5 rounded-lg bg-indigo-600/10 border border-indigo-500/20 text-indigo-400">
            <SearchCode className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <span className="font-mono text-sm font-bold text-white">
                {currentExecution.execution_id}
              </span>
              <span
                className={`inline-flex items-center px-2 py-0.5 rounded text-[10px] font-semibold ${
                  currentExecution.status === 'success'
                    ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50'
                    : 'bg-rose-950 text-rose-400 border border-rose-800/50'
                }`}
              >
                {currentExecution.status.toUpperCase()}
              </span>
              <span className="font-mono text-[10px] text-slate-400 bg-slate-950 px-2 py-0.5 rounded border border-slate-800">
                Mode: {currentExecution.mode}
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Tool: <code className="text-indigo-300 font-mono font-semibold">{currentExecution.tool_name}</code> | Duration:{' '}
              <span className="text-emerald-400 font-mono font-semibold">{currentExecution.duration_ms}ms</span> | Timestamp:{' '}
              {new Date(currentExecution.timestamp).toLocaleTimeString()}
            </p>
          </div>
        </div>

        {/* History Switcher Dropdown */}
        <div className="flex items-center space-x-2">
          <span className="text-xs text-slate-400">Trace:</span>
          <select
            value={currentExecution.execution_id}
            onChange={(e) => {
              const selected = executionHistory.find((x) => x.execution_id === e.target.value)
              if (selected) onSelectExecution(selected)
            }}
            className="bg-slate-950 border border-slate-800 text-xs text-slate-200 rounded-lg px-3 py-1.5 focus:outline-none focus:border-indigo-500 font-mono"
          >
            {executionHistory.map((rec) => (
              <option key={rec.execution_id} value={rec.execution_id}>
                {rec.tool_name} ({rec.duration_ms}ms) - {new Date(rec.timestamp).toLocaleTimeString()}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Main Inspector Tabs Container */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl">
        {/* Navigation Tabs */}
        <div className="px-5 border-b border-slate-800 flex items-center justify-between bg-slate-950">
          <div className="flex space-x-1">
            {[
              { id: 'timeline', label: '10-Step Execution Timeline' },
              { id: 'request', label: 'Raw JSON-RPC Request (stdio)' },
              { id: 'response', label: 'Raw JSON-RPC Response (stdio)' },
              { id: 'parsed', label: 'Parsed Tool Result' },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as any)}
                className={`px-4 py-3 text-xs font-semibold border-b-2 transition-all ${
                  activeTab === tab.id
                    ? 'border-indigo-500 text-indigo-400 bg-slate-900/50'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {activeTab !== 'timeline' && (
            <button
              onClick={() => {
                const text =
                  activeTab === 'request'
                    ? reqJsonStr
                    : activeTab === 'response'
                    ? respJsonStr
                    : parsedJsonStr
                copyToClipboard(text, activeTab)
              }}
              className="inline-flex items-center space-x-1.5 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium border border-slate-700 transition-colors"
            >
              {copied === activeTab ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copied === activeTab ? 'Copied!' : 'Copy JSON'}</span>
            </button>
          )}
        </div>

        {/* Tab 1: Visual Timeline */}
        {activeTab === 'timeline' && (
          <div className="p-6 space-y-6">
            <div className="space-y-4">
              {currentExecution.steps.map((st, idx) => {
                const isLast = idx === currentExecution.steps.length - 1
                return (
                  <div key={st.step} className="flex items-start space-x-4 relative">
                    {/* Connecting Line */}
                    {!isLast && (
                      <div className="absolute left-4 top-8 bottom-0 w-0.5 bg-slate-800" />
                    )}

                    {/* Step Icon */}
                    <div className="w-8 h-8 rounded-full bg-slate-950 border-2 border-indigo-500 text-indigo-400 font-bold text-xs flex items-center justify-center shrink-0 z-10">
                      {st.step}
                    </div>

                    {/* Step Content Card */}
                    <div className="flex-1 bg-slate-950 border border-slate-800 rounded-xl p-4 space-y-2">
                      <div className="flex items-center justify-between">
                        <h4 className="text-xs font-bold text-white tracking-wide uppercase">
                          {st.name}
                        </h4>
                        <span className="text-[10px] font-mono text-slate-500">
                          {new Date(st.timestamp).toLocaleTimeString()}
                        </span>
                      </div>

                      <p className="text-xs text-slate-300 leading-relaxed">
                        {st.description}
                      </p>

                      {st.data && (
                        <div className="mt-2 bg-slate-900 p-2.5 rounded-lg border border-slate-800/80 overflow-x-auto">
                          <pre className="text-[11px] font-mono text-slate-300">
                            {JSON.stringify(st.data, null, 2)}
                          </pre>
                        </div>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        )}

        {/* Tab 2: Raw JSON-RPC Request */}
        {activeTab === 'request' && (
          <div className="p-5">
            <div className="text-[11px] text-slate-400 mb-2 font-mono">
              Framed JSON-RPC 2.0 message dispatched to MCP Server via <span className="text-indigo-400">sys.stdin</span>:
            </div>
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800 overflow-x-auto">
              <pre className="text-xs font-mono text-indigo-300 leading-relaxed">
                {reqJsonStr}
              </pre>
            </div>
          </div>
        )}

        {/* Tab 3: Raw JSON-RPC Response */}
        {activeTab === 'response' && (
          <div className="p-5">
            <div className="text-[11px] text-slate-400 mb-2 font-mono">
              Framed JSON-RPC 2.0 message received from MCP Server via <span className="text-emerald-400">sys.stdout</span>:
            </div>
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800 overflow-x-auto">
              <pre className="text-xs font-mono text-emerald-300 leading-relaxed">
                {respJsonStr}
              </pre>
            </div>
          </div>
        )}

        {/* Tab 4: Parsed Tool Result */}
        {activeTab === 'parsed' && (
          <div className="p-5">
            <div className="text-[11px] text-slate-400 mb-2 font-mono">
              Unwrapped return dictionary extracted from protocol text content:
            </div>
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800 overflow-x-auto">
              <pre className="text-xs font-mono text-slate-200 leading-relaxed">
                {parsedJsonStr}
              </pre>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
