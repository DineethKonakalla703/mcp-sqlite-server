import React, { useState } from 'react'
import {
  CheckCircle2,
  Clock,
  History,
  Search,
  SearchCode,
  Terminal,
  XCircle,
} from 'lucide-react'
import { ExecutionRecord } from '../types'

interface HistoryViewProps {
  executions: ExecutionRecord[]
  onInspectExecution: (exec: ExecutionRecord) => void
}

export const HistoryView: React.FC<HistoryViewProps> = ({
  executions,
  onInspectExecution,
}) => {
  const [filterTool, setFilterTool] = useState<string>('all')
  const [filterStatus, setFilterStatus] = useState<string>('all')
  const [search, setSearch] = useState<string>('')

  const toolsList = Array.from(new Set(executions.map((e) => e.tool_name)))

  const filtered = executions.filter((rec) => {
    if (filterTool !== 'all' && rec.tool_name !== filterTool) return false
    if (filterStatus !== 'all' && rec.status !== filterStatus) return false
    if (search.trim()) {
      const q = search.toLowerCase()
      const matchName = rec.tool_name.toLowerCase().includes(q)
      const matchReq = rec.user_request.toLowerCase().includes(q)
      const matchId = rec.execution_id.toLowerCase().includes(q)
      if (!matchName && !matchReq && !matchId) return false
    }
    return true
  })

  return (
    <div className="space-y-5">
      {/* Filters Bar */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4 shadow-xl">
        <div className="flex flex-wrap items-center gap-3 flex-1">
          {/* Search */}
          <div className="relative min-w-[220px]">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-3" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search history by keyword or ID..."
              className="w-full bg-slate-950 border border-slate-800 rounded-lg pl-8 pr-3 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
            />
          </div>

          {/* Tool Filter */}
          <select
            value={filterTool}
            onChange={(e) => setFilterTool(e.target.value)}
            className="bg-slate-950 border border-slate-800 text-xs text-slate-200 rounded-lg px-3 py-1.5 focus:outline-none focus:border-indigo-500 font-mono"
          >
            <option value="all">All Tools ({toolsList.length})</option>
            {toolsList.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>

          {/* Status Filter */}
          <select
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="bg-slate-950 border border-slate-800 text-xs text-slate-200 rounded-lg px-3 py-1.5 focus:outline-none focus:border-indigo-500"
          >
            <option value="all">All Statuses</option>
            <option value="success">Success Only</option>
            <option value="error">Errors Only</option>
          </select>
        </div>

        <div className="text-xs text-slate-400 font-mono">
          {filtered.length} of {executions.length} recorded invocations
        </div>
      </div>

      {/* History Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl">
        {filtered.length === 0 ? (
          <div className="p-12 text-center text-xs text-slate-500 flex flex-col items-center justify-center space-y-2">
            <History className="w-8 h-8 text-slate-600" />
            <span>No executions found matching your filters.</span>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="bg-slate-950 text-slate-400 font-mono border-b border-slate-800 text-[11px]">
                  <th className="p-3">Execution ID</th>
                  <th className="p-3">Tool Name</th>
                  <th className="p-3">Prompt / Origin</th>
                  <th className="p-3">Mode</th>
                  <th className="p-3">Duration</th>
                  <th className="p-3">Status</th>
                  <th className="p-3">Timestamp</th>
                  <th className="p-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {filtered.map((rec) => (
                  <tr key={rec.execution_id} className="hover:bg-slate-800/40 transition-colors">
                    <td className="p-3 text-slate-400 font-bold">
                      {rec.execution_id}
                    </td>
                    <td className="p-3 text-indigo-300 font-semibold">
                      {rec.tool_name}
                    </td>
                    <td className="p-3 font-sans text-slate-300 max-w-[240px] truncate">
                      {rec.user_request}
                    </td>
                    <td className="p-3">
                      <span className="text-[10px] bg-slate-950 px-2 py-0.5 rounded border border-slate-800 text-slate-400">
                        {rec.mode}
                      </span>
                    </td>
                    <td className="p-3 text-emerald-400">
                      {rec.duration_ms}ms
                    </td>
                    <td className="p-3">
                      <span
                        className={`inline-flex items-center space-x-1 px-2 py-0.5 rounded text-[10px] font-semibold ${
                          rec.status === 'success'
                            ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50'
                            : 'bg-rose-950 text-rose-400 border border-rose-800/50'
                        }`}
                      >
                        {rec.status === 'success' ? (
                          <CheckCircle2 className="w-3 h-3 text-emerald-400" />
                        ) : (
                          <XCircle className="w-3 h-3 text-rose-400" />
                        )}
                        <span>{rec.status}</span>
                      </span>
                    </td>
                    <td className="p-3 text-[11px] text-slate-500">
                      {new Date(rec.timestamp).toLocaleTimeString()}
                    </td>
                    <td className="p-3 text-right font-sans">
                      <button
                        onClick={() => onInspectExecution(rec)}
                        className="inline-flex items-center space-x-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700 transition-colors"
                      >
                        <SearchCode className="w-3 h-3" />
                        <span>Inspect</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
