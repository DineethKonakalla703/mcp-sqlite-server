import React, { useState, useEffect, useCallback } from 'react'
import { Sidebar, TabType } from './components/Sidebar'
import { Navbar } from './components/Navbar'
import { OverviewDashboard } from './views/OverviewDashboard'
import { ChatView } from './views/ChatView'
import { ToolExplorerView } from './views/ToolExplorerView'
import { ExecutionInspectorView } from './views/ExecutionInspectorView'
import { DatabaseExplorerView } from './views/DatabaseExplorerView'
import { HistoryView } from './views/HistoryView'
import { SettingsView } from './views/SettingsView'
import {
  DashboardMetrics,
  DatabaseOverview,
  ExecutionRecord,
  MCPTool,
} from './types'
import {
  ensureSession,
  fetchDatabaseOverview,
  fetchExecutions,
  fetchHealth,
  fetchMetrics,
  fetchTools,
  getAdminToken,
  setAdminToken,
} from './api'

export function App() {
  const [activeTab, setActiveTab] = useState<TabType>('overview')
  const [chatMode, setChatMode] = useState<'offline' | 'live_ai'>('offline')
  const [adminToken, setAdminTokenState] = useState('')
  const [health, setHealth] = useState<{ mcp_server_connected?: boolean; uptime_seconds?: number } | null>(null)
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null)
  const [tools, setTools] = useState<MCPTool[]>([])
  const [executions, setExecutions] = useState<ExecutionRecord[]>([])
  const [currentExecution, setCurrentExecution] = useState<ExecutionRecord | null>(null)
  const [dbOverview, setDbOverview] = useState<DatabaseOverview | null>(null)
  const [isRefreshing, setIsRefreshing] = useState(false)

  const refreshAllData = useCallback(async (tokenOverride?: string) => {
    setIsRefreshing(true)
    try {
      await ensureSession().catch(() => null)
      const tok = (tokenOverride ?? getAdminToken()).trim()
      const [h, m, t, e, db] = await Promise.all([
        fetchHealth().catch(() => null),
        tok ? fetchMetrics(tok).catch(() => null) : Promise.resolve(null),
        fetchTools().catch(() => ({ tools: [], count: 0 })),
        fetchExecutions(50).catch(() => ({ executions: [], count: 0 })),
        tok ? fetchDatabaseOverview(tok).catch(() => null) : Promise.resolve(null),
      ])

      if (h) setHealth(h)
      setMetrics(m)
      if (t) setTools(t.tools)
      if (e) {
        setExecutions(e.executions)
        if (e.executions.length > 0) {
          setCurrentExecution((prev) => prev ?? e.executions[0])
        }
      }
      setDbOverview(db)
    } finally {
      setIsRefreshing(false)
    }
  }, [])

  const handleUpdateAdminToken = (nextToken: string) => {
    const trimmed = nextToken.trim()
    setAdminToken(trimmed)
    setAdminTokenState(trimmed)
    if (trimmed) {
      void refreshAllData(trimmed)
    } else {
      setMetrics(null)
      setDbOverview(null)
    }
  }

  useEffect(() => {
    const initialTimer = setTimeout(() => {
      void refreshAllData()
    }, 0)
    const interval = setInterval(() => {
      void refreshAllData()
    }, 10000)
    return () => {
      clearTimeout(initialTimer)
      clearInterval(interval)
    }
  }, [refreshAllData])

  const handleInspectExecution = (record: ExecutionRecord) => {
    setCurrentExecution(record)
    setActiveTab('inspector')
  }

  const handleSwitchMode = (newMode: string) => {
    if (newMode === 'offline' || newMode === 'live_ai') {
      setChatMode(newMode)
    }
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-950 font-sans text-slate-100">
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        toolCount={tools.length}
      />

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <Navbar
          metrics={metrics}
          health={health}
          chatMode={chatMode}
          activeTab={activeTab}
          onRefresh={() => void refreshAllData()}
          isRefreshing={isRefreshing}
        />

        <main className="flex-1 overflow-y-auto p-6 bg-slate-950">
          <div className="max-w-7xl mx-auto">
            {activeTab === 'overview' && (
              <OverviewDashboard
                metrics={metrics}
                recentExecutions={executions}
                onSelectTab={setActiveTab}
                onInspectExecution={handleInspectExecution}
              />
            )}

            {activeTab === 'chat' && (
              <ChatView
                onInspectExecution={handleInspectExecution}
                activeMode={chatMode}
                onSwitchMode={handleSwitchMode}
                onToolExecuted={refreshAllData}
              />
            )}

            {activeTab === 'tools' && (
              <ToolExplorerView
                tools={tools}
                onInspectExecution={handleInspectExecution}
                onToolExecuted={refreshAllData}
              />
            )}

            {activeTab === 'inspector' && (
              <ExecutionInspectorView
                currentExecution={currentExecution}
                executionHistory={executions}
                onSelectExecution={setCurrentExecution}
              />
            )}

            {activeTab === 'database' && (
              <DatabaseExplorerView
                overview={dbOverview}
                adminToken={adminToken}
                onAdminTokenChange={handleUpdateAdminToken}
                onRefreshOverview={() => void refreshAllData()}
              />
            )}

            {activeTab === 'history' && (
              <HistoryView
                executions={executions}
                onInspectExecution={handleInspectExecution}
              />
            )}

            {activeTab === 'settings' && (
              <SettingsView
                adminToken={adminToken}
                onAdminTokenChange={handleUpdateAdminToken}
                onRefreshAll={() => void refreshAllData()}
              />
            )}
          </div>
        </main>
      </div>
    </div>
  )
}

export default App
