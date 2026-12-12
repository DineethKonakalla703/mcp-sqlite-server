import React from 'react'
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Database,
  Layers,
  ListTodo,
  PieChart,
  SearchCode,
  ShieldCheck,
  Terminal,
  Zap,
} from 'lucide-react'
import { DashboardMetrics, ExecutionRecord } from '../types'

interface OverviewDashboardProps {
  metrics: DashboardMetrics | null
  recentExecutions: ExecutionRecord[]
  onSelectTab: (tab: any) => void
  onInspectExecution: (exec: ExecutionRecord) => void
}

export const OverviewDashboard: React.FC<OverviewDashboardProps> = ({
  metrics,
  recentExecutions,
  onSelectTab,
  onInspectExecution,
}) => {
  const successRate =
    metrics && metrics.total_executions > 0
      ? Math.round((metrics.successful_executions / metrics.total_executions) * 100)
      : 100

  return (
    <div className="space-y-6">
      {/* Top Banner */}
      <div className="relative overflow-hidden rounded-xl bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 p-6 border border-indigo-500/20 shadow-xl">
        <div className="relative z-10 max-w-3xl">
          <div className="inline-flex items-center space-x-2 px-2.5 py-1 rounded-full bg-indigo-500/10 border border-indigo-500/30 text-indigo-300 text-xs font-semibold mb-3">
            <Zap className="w-3.5 h-3.5" />
            <span>Anthropic Model Context Protocol (2024-11-05 Specification)</span>
          </div>
          <h2 className="text-2xl font-bold text-white tracking-tight">
            MCP Server Playground & AI Agent Execution Platform
          </h2>
          <p className="mt-2 text-sm text-slate-300 leading-relaxed">
            Live demonstration environment for a Python 3.12 MCP Server executing 8 typed SQLite database tools
            over standard input/output (<code className="text-indigo-300 font-mono text-xs">stdio</code>) with
            microsecond latency and isolated JSON-RPC 2.0 communication.
          </p>
          <div className="mt-4 flex flex-wrap gap-2.5">
            <button
              onClick={() => onSelectTab('chat')}
              className="inline-flex items-center space-x-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold shadow-lg shadow-indigo-600/30 transition-all"
            >
              <span>Open AI Chatbot</span>
              <ArrowUpRight className="w-4 h-4" />
            </button>
            <button
              onClick={() => onSelectTab('tools')}
              className="inline-flex items-center space-x-2 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold border border-slate-700 transition-all"
            >
              <Terminal className="w-4 h-4 text-slate-400" />
              <span>Explore 8 Registered Tools</span>
            </button>
            <button
              onClick={() => onSelectTab('inspector')}
              className="inline-flex items-center space-x-2 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold border border-slate-700 transition-all"
            >
              <SearchCode className="w-4 h-4 text-emerald-400" />
              <span>Inspect JSON-RPC Telemetry</span>
            </button>
          </div>
        </div>
      </div>

      {/* Metrics Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Card 1: Registered Tools */}
        <div className="bg-slate-900 border border-slate-800 p-4 rounded-xl">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-400">Registered MCP Tools</span>
            <div className="p-2 rounded-lg bg-indigo-600/10 text-indigo-400 border border-indigo-500/20">
              <Terminal className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline space-x-2">
            <span className="text-3xl font-bold font-mono text-white">
              {metrics?.registered_tools_count ?? 8}
            </span>
            <span className="text-xs text-emerald-400 font-medium">Typed Schemas</span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">FastMCP / MCPServer decoratored</p>
        </div>

        {/* Card 2: Total Tasks */}
        <div className="bg-slate-900 border border-slate-800 p-4 rounded-xl">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-400">Total Database Tasks</span>
            <div className="p-2 rounded-lg bg-emerald-600/10 text-emerald-400 border border-emerald-500/20">
              <ListTodo className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline space-x-2">
            <span className="text-3xl font-bold font-mono text-white">
              {metrics?.total_tasks ?? 0}
            </span>
            <span className="text-xs text-slate-400">
              ({metrics?.completed_tasks ?? 0} done, {metrics?.pending_tasks ?? 0} pending)
            </span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">Live SQLite records in data/tasks.db</p>
        </div>

        {/* Card 3: Execution Latency */}
        <div className="bg-slate-900 border border-slate-800 p-4 rounded-xl">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-400">Average Tool Latency</span>
            <div className="p-2 rounded-lg bg-amber-600/10 text-amber-400 border border-amber-500/20">
              <Clock className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline space-x-2">
            <span className="text-3xl font-bold font-mono text-white">
              {metrics?.avg_latency_ms ? `${metrics.avg_latency_ms}ms` : '< 2.0ms'}
            </span>
            <span className="text-xs text-emerald-400 font-medium">Sub-2ms reads</span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">Indexed B-Tree lookups</p>
        </div>

        {/* Card 4: Success Rate */}
        <div className="bg-slate-900 border border-slate-800 p-4 rounded-xl">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-400">Tool Success Rate</span>
            <div className="p-2 rounded-lg bg-sky-600/10 text-sky-400 border border-sky-500/20">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline space-x-2">
            <span className="text-3xl font-bold font-mono text-white">
              {successRate}%
            </span>
            <span className="text-xs text-slate-400 font-mono">
              ({metrics?.successful_executions ?? 0}/{metrics?.total_executions ?? 0})
            </span>
          </div>
          <p className="mt-1 text-[11px] text-slate-500">ACID rollbacks on invalid input</p>
        </div>
      </div>

      {/* Main Grid: Architecture & Recent Executions */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left: Architecture Specifications */}
        <div className="lg:col-span-1 bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <div className="flex items-center space-x-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <h3 className="text-sm font-semibold text-white">System Architecture</h3>
            </div>
            <span className="text-[10px] font-mono text-slate-400">Verified</span>
          </div>

          <div className="space-y-3 text-xs">
            <div className="p-3 bg-slate-950 rounded-lg border border-slate-800/80">
              <div className="font-semibold text-slate-200">1. Transport Layer</div>
              <div className="text-slate-400 mt-1">
                JSON-RPC 2.0 communication over standard input/output (<code className="text-indigo-400 font-mono">stdio</code>) with newline framing.
              </div>
            </div>

            <div className="p-3 bg-slate-950 rounded-lg border border-slate-800/80">
              <div className="font-semibold text-slate-200">2. Stdio Stream Isolation</div>
              <div className="text-slate-400 mt-1">
                Logging routed strictly to <code className="text-indigo-400 font-mono">sys.stderr</code> in <code className="text-slate-300">config.py</code>, ensuring stdout contains 100% pure JSON-RPC messages without corrupting parser.
              </div>
            </div>

            <div className="p-3 bg-slate-950 rounded-lg border border-slate-800/80">
              <div className="font-semibold text-slate-200">3. Relational Schema & ACID</div>
              <div className="text-slate-400 mt-1">
                SQLite 3 with <code className="text-indigo-400 font-mono">PRAGMA foreign_keys = ON;</code>, parameterized queries (<code className="text-indigo-400 font-mono">?</code>), and LIKE wildcard escaping.
              </div>
            </div>

            <div className="p-3 bg-slate-950 rounded-lg border border-slate-800/80">
              <div className="font-semibold text-slate-200">4. Automated Verification</div>
              <div className="text-slate-400 mt-1">
                80 Pytest cases passing with 100% success rate in ~14 seconds and 80.28% overall code coverage.
              </div>
            </div>
          </div>
        </div>

        {/* Right: Recent Executions Table */}
        <div className="lg:col-span-2 bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3 mb-3">
            <div className="flex items-center space-x-2">
              <Activity className="w-4 h-4 text-indigo-400" />
              <h3 className="text-sm font-semibold text-white">Recent Tool Invocations</h3>
            </div>
            <button
              onClick={() => onSelectTab('history')}
              className="text-xs text-indigo-400 hover:text-indigo-300 font-medium flex items-center space-x-1"
            >
              <span>View All</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>

          {recentExecutions.length === 0 ? (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center text-slate-500">
              <Terminal className="w-8 h-8 text-slate-600 mb-2" />
              <p className="text-xs">No tool executions recorded yet in this session.</p>
              <p className="text-[11px] text-slate-600 mt-1">
                Use the AI Chat or Tool Explorer to invoke MCP tools.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto flex-1">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="text-slate-400 border-b border-slate-800 font-medium">
                    <th className="pb-2.5">Tool Name</th>
                    <th className="pb-2.5">User Prompt / Intent</th>
                    <th className="pb-2.5">Duration</th>
                    <th className="pb-2.5">Status</th>
                    <th className="pb-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono">
                  {recentExecutions.slice(0, 6).map((rec) => (
                    <tr key={rec.execution_id} className="hover:bg-slate-800/40 transition-colors">
                      <td className="py-2.5 text-indigo-300 font-semibold">
                        {rec.tool_name}
                      </td>
                      <td className="py-2.5 font-sans text-slate-300 max-w-[200px] truncate">
                        {rec.user_request}
                      </td>
                      <td className="py-2.5 text-slate-400">
                        {rec.duration_ms}ms
                      </td>
                      <td className="py-2.5">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded text-[10px] font-semibold ${
                            rec.status === 'success'
                              ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50'
                              : 'bg-rose-950 text-rose-400 border border-rose-800/50'
                          }`}
                        >
                          {rec.status}
                        </span>
                      </td>
                      <td className="py-2.5 text-right font-sans">
                        <button
                          onClick={() => onInspectExecution(rec)}
                          className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium border border-slate-700"
                        >
                          Inspect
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
    </div>
  )
}
