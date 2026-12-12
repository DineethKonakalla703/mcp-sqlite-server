import React from 'react'
import {
  Activity,
  Bot,
  Database,
  History,
  Layers,
  SearchCode,
  Settings,
  Terminal,
} from 'lucide-react'

export type TabType =
  | 'overview'
  | 'chat'
  | 'tools'
  | 'inspector'
  | 'database'
  | 'history'
  | 'settings'

interface SidebarProps {
  activeTab: TabType
  setActiveTab: (tab: TabType) => void
  toolCount: number
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  setActiveTab,
  toolCount,
}) => {
  const navItems = [
    { id: 'overview', label: 'Overview', icon: Activity },
    { id: 'chat', label: 'AI Chat', icon: Bot, badge: 'Live / Offline' },
    { id: 'tools', label: 'Tool Explorer', icon: Terminal, count: toolCount },
    { id: 'inspector', label: 'Execution Inspector', icon: SearchCode, highlight: true },
    { id: 'database', label: 'Database Explorer', icon: Database },
    { id: 'history', label: 'Execution History', icon: History },
    { id: 'settings', label: 'Settings', icon: Settings },
  ]

  return (
    <aside className="w-64 bg-slate-900 border-r border-slate-800 flex flex-col shrink-0 select-none">
      {/* Brand Header */}
      <div className="p-4 border-b border-slate-800 flex items-center space-x-3">
        <div className="w-9 h-9 rounded-lg bg-indigo-600 flex items-center justify-center text-white shadow-lg shadow-indigo-500/20">
          <Layers className="w-5 h-5" />
        </div>
        <div>
          <h1 className="font-bold text-sm tracking-wide text-white">
            MCP Playground
          </h1>
          <p className="text-[11px] text-slate-400">AI Agent Execution Engine</p>
        </div>
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
        <div className="text-[10px] uppercase font-semibold text-slate-500 px-3 py-1">
          Navigation
        </div>
        {navItems.map((item) => {
          const Icon = item.icon
          const isActive = activeTab === item.id
          return (
            <button
              key={item.id}
              onClick={() => setActiveTab(item.id as TabType)}
              className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-xs font-medium transition-all ${
                isActive
                  ? 'bg-indigo-600/15 text-indigo-400 border border-indigo-500/30 font-semibold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/60'
              }`}
            >
              <div className="flex items-center space-x-2.5">
                <Icon className={`w-4 h-4 ${isActive ? 'text-indigo-400' : 'text-slate-400'}`} />
                <span>{item.label}</span>
              </div>
              {item.badge && (
                <span className="text-[9px] bg-slate-800 text-slate-300 px-1.5 py-0.5 rounded border border-slate-700">
                  {item.badge}
                </span>
              )}
              {item.count !== undefined && (
                <span className="text-[10px] font-mono bg-indigo-950 text-indigo-300 px-1.5 py-0.2 rounded border border-indigo-800/40">
                  {item.count}
                </span>
              )}
              {item.highlight && (
                <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              )}
            </button>
          )
        })}
      </nav>

      {/* Protocol Badge Footer */}
      <div className="p-3 border-t border-slate-800/80 bg-slate-900/50">
        <div className="bg-slate-950 p-2.5 rounded-lg border border-slate-800">
          <div className="flex items-center justify-between text-[11px] mb-1">
            <span className="text-slate-400 font-medium">Protocol Transport</span>
            <span className="text-emerald-400 font-mono text-[10px]">stdio / JSON-RPC</span>
          </div>
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-slate-400 font-medium">SDK Integration</span>
            <span className="text-slate-300 font-mono text-[10px]">mcp-sdk 2.2</span>
          </div>
        </div>
      </div>
    </aside>
  )
}
