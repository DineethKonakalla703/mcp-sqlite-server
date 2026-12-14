import React from 'react'
import {
  Activity,
  Cpu,
  RefreshCw,
  Server,
  Zap,
} from 'lucide-react'
import { DashboardMetrics } from '../types'

interface NavbarProps {
  metrics: DashboardMetrics | null
  health: { mcp_server_connected?: boolean; uptime_seconds?: number } | null
  chatMode: 'offline' | 'live_ai'
  activeTab: string
  onRefresh: () => void
  isRefreshing: boolean
}

export const Navbar: React.FC<NavbarProps> = ({
  metrics,
  health,
  chatMode,
  activeTab,
  onRefresh,
  isRefreshing,
}) => {
  const titles: Record<string, { title: string; subtitle: string }> = {
    overview: {
      title: 'System Overview & Telemetry',
      subtitle: 'Real-time MCP Server health and aggregate task metrics',
    },
    chat: {
      title: 'AI Agent Natural Language Interface',
      subtitle: 'Dispatches natural language prompts to MCP tool invocations',
    },
    tools: {
      title: 'MCP Tool Catalog & Manual Runner',
      subtitle: '8 dynamically registered SQLite database tools over stdio',
    },
    inspector: {
      title: 'JSON-RPC 2.0 Execution Inspector',
      subtitle: '10-step request-response telemetry and raw protocol payload trace',
    },
    database: {
      title: 'SQLite Database Explorer',
      subtitle: 'Safe, read-only table viewer for tasks, projects, and junction mappings',
    },
    history: {
      title: 'Invocation History & Latency Log',
      subtitle: 'Complete chronological audit log of all tool calls and timings',
    },
    settings: {
      title: 'Platform Configuration & Settings',
      subtitle: 'Switch execution modes, configure LLM endpoints, and manage data',
    },
  }

  const current = titles[activeTab] || {
    title: 'MCP Server Playground',
    subtitle: 'Model Context Protocol Execution Engine',
  }

  return (
    <header className="h-16 bg-slate-900/80 backdrop-blur border-b border-slate-800 px-6 flex items-center justify-between z-10">
      <div>
        <h2 className="text-base font-semibold text-white tracking-tight">
          {current.title}
        </h2>
        <p className="text-xs text-slate-400">{current.subtitle}</p>
      </div>

      <div className="flex items-center space-x-3">
        {/* Status Indicator Pill */}
        <div className="flex items-center space-x-2 bg-slate-950 px-3 py-1.5 rounded-full border border-slate-800 text-xs">
          <span
            className={`w-2 h-2 rounded-full ${
              (health?.mcp_server_connected ?? metrics?.server_connected)
                ? 'bg-emerald-500 animate-pulse'
                : 'bg-rose-500'
            }`}
          />
          <span className="text-slate-300 font-medium">
            {(health?.mcp_server_connected ?? metrics?.server_connected)
              ? 'MCP Server Active'
              : 'Disconnected'}
          </span>
          <span className="text-slate-600">|</span>
          <span className="text-slate-400 font-mono text-[11px]">
            {(health?.uptime_seconds ?? metrics?.uptime_seconds)
              ? `${health?.uptime_seconds ?? metrics?.uptime_seconds}s uptime`
              : 'stdio'}
          </span>
        </div>

        {/* Active Mode Pill */}
        <div className="flex items-center space-x-1.5 bg-indigo-950/60 px-3 py-1.5 rounded-full border border-indigo-800/50 text-xs">
          <Zap className="w-3.5 h-3.5 text-indigo-400" />
          <span className="text-indigo-200 font-medium">
            {(metrics?.active_mode ?? chatMode) === 'live_ai'
              ? `Live AI (${metrics?.llm_provider || 'llm'}: ${metrics?.llm_model || 'configured'})`
              : 'Offline Rule Mode (Non-LLM)'}
          </span>
        </div>

        {/* Refresh Button */}
        <button
          onClick={onRefresh}
          disabled={isRefreshing}
          className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors disabled:opacity-50"
          title="Refresh Data"
        >
          <RefreshCw className={`w-4 h-4 ${isRefreshing ? 'animate-spin' : ''}`} />
        </button>
      </div>
    </header>
  )
}
