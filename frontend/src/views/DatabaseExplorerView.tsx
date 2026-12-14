import React, { useState, useEffect, useCallback } from 'react'
import {
  Database,
  Filter,
  Key,
  Layers,
  Lock,
  RefreshCw,
  Search,
  Table as TableIcon,
} from 'lucide-react'
import { DatabaseOverview } from '../types'
import { fetchDatabaseOverview, fetchTableRecords } from '../api'

interface DatabaseExplorerViewProps {
  overview: DatabaseOverview | null
  adminToken: string
  onAdminTokenChange: (token: string) => void
  onRefreshOverview: () => void
}

export const DatabaseExplorerView: React.FC<DatabaseExplorerViewProps> = ({
  overview,
  adminToken,
  onAdminTokenChange,
  onRefreshOverview,
}) => {
  const [selectedTable, setSelectedTable] = useState<string>('tasks')
  const [records, setRecords] = useState<any[]>([])
  const [totalCount, setTotalCount] = useState<number>(0)
  const [search, setSearch] = useState('')
  const [tokenInput, setTokenInput] = useState(adminToken)
  const [authError, setAuthError] = useState<string | null>(null)
  const [limit] = useState(25)
  const [offset, setOffset] = useState(0)
  const [isLoading, setIsLoading] = useState(false)
  const [activeSubTab, setActiveSubTab] = useState<'records' | 'schema'>('records')

  const loadRecords = useCallback(
    async (tableName: string, currentOffset = 0, currentSearch = '') => {
      if (!adminToken.trim()) {
        setRecords([])
        setTotalCount(0)
        return
      }
      setIsLoading(true)
      setAuthError(null)
      try {
        const data = await fetchTableRecords(tableName, limit, currentOffset, currentSearch, adminToken)
        setRecords(data.rows)
        setTotalCount(data.total)
      } catch (err: any) {
        setAuthError(err.message || 'Authorization required to inspect database tables.')
      } finally {
        setIsLoading(false)
      }
    },
    [limit, adminToken]
  )

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadRecords(selectedTable, 0, '')
    }, 0)
    return () => clearTimeout(timer)
  }, [selectedTable, loadRecords])

  const handleUnlockDb = async (e: React.FormEvent) => {
    e.preventDefault()
    const tok = tokenInput.trim()
    if (!tok) {
      setAuthError('MCP_ADMIN_TOKEN is required to inspect database tables.')
      return
    }
    setAuthError(null)
    try {
      await fetchTableRecords(selectedTable, 1, 0, '', tok)
      onAdminTokenChange(tok)
    } catch (err: any) {
      setAuthError(err.message || 'Invalid admin token.')
    }
  }

  const handleSelectTable = (tName: string) => {
    setSelectedTable(tName)
    setOffset(0)
    setSearch('')
  }

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setOffset(0)
    loadRecords(selectedTable, 0, search)
  }

  const tableMeta = overview?.tables[selectedTable]

  if (!adminToken.trim()) {
    return (
      <div className="max-w-lg mx-auto mt-12 bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4 shadow-xl">
        <div className="flex items-center space-x-2 text-amber-400">
          <Lock className="w-5 h-5" />
          <h3 className="text-sm font-bold text-white">Protected Database Explorer</h3>
        </div>
        <p className="text-xs text-slate-300 leading-relaxed">
          Database tables and aggregate system telemetry require local admin authorization (<code className="text-indigo-300 font-mono">MCP_ADMIN_TOKEN</code>). Anonymous sessions cannot inspect SQLite records directly.
        </p>
        <form onSubmit={handleUnlockDb} className="space-y-3">
          <input
            type="password"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="Paste MCP_ADMIN_TOKEN"
            className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono"
          />
          {authError && (
            <div className="text-xs text-rose-400">{authError}</div>
          )}
          <button
            type="submit"
            className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold"
          >
            Unlock Database Explorer
          </button>
        </form>
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {/* Table Selector Tabs */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-3 flex flex-wrap items-center justify-between gap-3 shadow-xl">
        <div className="flex items-center space-x-2">
          {['tasks', 'projects', 'task_projects'].map((tName) => {
            const count = overview?.tables[tName]?.count ?? 0
            const isSelected = selectedTable === tName
            return (
              <button
                key={tName}
                onClick={() => handleSelectTable(tName)}
                className={`inline-flex items-center space-x-2 px-3.5 py-2 rounded-lg text-xs font-mono font-medium transition-all ${
                  isSelected
                    ? 'bg-indigo-600 text-white shadow-md'
                    : 'bg-slate-950 text-slate-400 hover:text-white border border-slate-800'
                }`}
              >
                <TableIcon className="w-3.5 h-3.5" />
                <span>{tName}</span>
                <span className="text-[10px] bg-slate-900/60 px-1.5 py-0.2 rounded text-slate-300">
                  {count}
                </span>
              </button>
            )
          })}
        </div>

        <div className="flex items-center space-x-2">
          {/* Sub-view toggle: records vs schema */}
          <div className="bg-slate-950 p-1 rounded-lg border border-slate-800 text-xs flex space-x-1">
            <button
              onClick={() => setActiveSubTab('records')}
              className={`px-3 py-1 rounded font-medium transition-all ${
                activeSubTab === 'records'
                  ? 'bg-slate-800 text-white'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Data Records
            </button>
            <button
              onClick={() => setActiveSubTab('schema')}
              className={`px-3 py-1 rounded font-medium transition-all ${
                activeSubTab === 'schema'
                  ? 'bg-slate-800 text-white'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Schema & Keys
            </button>
          </div>

          <button
            onClick={() => {
              onRefreshOverview()
              loadRecords(selectedTable, offset, search)
            }}
            disabled={isLoading}
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
            title="Refresh Table"
          >
            <RefreshCw className={`w-4 h-4 ${isLoading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* View 1: Data Records */}
      {activeSubTab === 'records' && (
        <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl flex flex-col">
          {/* Search Bar */}
          <div className="p-4 border-b border-slate-800 bg-slate-950 flex items-center justify-between">
            <form onSubmit={handleSearchSubmit} className="flex items-center space-x-2 max-w-sm flex-1">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-3" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder={`Search ${selectedTable}...`}
                  className="w-full bg-slate-900 border border-slate-800 rounded-lg pl-8 pr-3 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
                />
              </div>
              <button
                type="submit"
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700"
              >
                Search
              </button>
            </form>

            <div className="text-xs text-slate-400 font-mono">
              Showing {records.length} of {totalCount} records
            </div>
          </div>

          {/* Records Table */}
          <div className="overflow-x-auto">
            {records.length === 0 ? (
              <div className="p-12 text-center text-xs text-slate-500">
                No records found in table <code className="text-indigo-400 font-mono">{selectedTable}</code>.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="bg-slate-950 text-slate-400 font-mono border-b border-slate-800 text-[11px]">
                    {Object.keys(records[0]).map((col) => (
                      <th key={col} className="p-3 font-semibold uppercase">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-sans">
                  {records.map((row, idx) => (
                    <tr key={idx} className="hover:bg-slate-800/40 transition-colors">
                      {Object.entries(row).map(([key, val]: any, cIdx) => {
                        let renderVal = String(val ?? '')
                        if (key === 'status') {
                          const isDone = val === 'completed'
                          const isProg = val === 'in_progress'
                          return (
                            <td key={cIdx} className="p-3">
                              <span
                                className={`px-2 py-0.5 rounded text-[10px] font-mono font-semibold ${
                                  isDone
                                    ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50'
                                    : isProg
                                    ? 'bg-sky-950 text-sky-400 border border-sky-800/50'
                                    : 'bg-amber-950 text-amber-400 border border-amber-800/50'
                                }`}
                              >
                                {renderVal}
                              </span>
                            </td>
                          )
                        }
                        if (key === 'priority') {
                          const isUrgent = val === 'urgent'
                          const isHigh = val === 'high'
                          return (
                            <td key={cIdx} className="p-3">
                              <span
                                className={`px-2 py-0.5 rounded text-[10px] font-mono font-semibold ${
                                  isUrgent
                                    ? 'bg-rose-950 text-rose-400 border border-rose-800/50'
                                    : isHigh
                                    ? 'bg-amber-950 text-amber-400 border border-amber-800/50'
                                    : 'bg-slate-950 text-slate-300 border border-slate-800'
                                }`}
                              >
                                {renderVal}
                              </span>
                            </td>
                          )
                        }
                        if (key === 'id' || key === 'task_id' || key === 'project_id') {
                          return (
                            <td key={cIdx} className="p-3 font-mono text-indigo-400 font-semibold">
                              #{renderVal}
                            </td>
                          )
                        }
                        return (
                          <td key={cIdx} className="p-3 text-slate-300 max-w-[300px] truncate">
                            {renderVal || <span className="text-slate-600 italic">null</span>}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* View 2: Schema & Foreign Keys */}
      {activeSubTab === 'schema' && tableMeta && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {/* Columns */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
            <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center space-x-2">
              <TableIcon className="w-4 h-4 text-indigo-400" />
              <span>Column Definitions ({tableMeta.columns.length})</span>
            </h3>
            <div className="divide-y divide-slate-800/80 font-mono text-xs">
              {tableMeta.columns.map((col) => (
                <div key={col.cid} className="py-2.5 flex items-center justify-between">
                  <div className="flex items-center space-x-2">
                    {col.pk && (
                      <span title="Primary Key">
                        <Key className="w-3.5 h-3.5 text-amber-400" />
                      </span>
                    )}
                    <span className="font-semibold text-slate-200">{col.name}</span>
                  </div>
                  <div className="flex items-center space-x-2 text-[11px]">
                    <span className="text-indigo-400">{col.type}</span>
                    {col.notnull && (
                      <span className="bg-slate-800 text-slate-400 px-1.5 py-0.2 rounded text-[10px]">
                        NOT NULL
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Foreign Keys & Constraints */}
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
            <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center space-x-2">
              <Key className="w-4 h-4 text-amber-400" />
              <span>Foreign Key Relationships</span>
            </h3>
            {tableMeta.foreign_keys.length === 0 ? (
              <div className="text-xs text-slate-500 py-4 italic">
                No outbound foreign key constraints defined on table `{selectedTable}`.
              </div>
            ) : (
              <div className="space-y-3 font-mono text-xs">
                {tableMeta.foreign_keys.map((fk) => (
                  <div key={fk.id} className="p-3 bg-slate-950 rounded-lg border border-slate-800">
                    <div className="text-slate-300">
                      <span className="text-amber-400 font-semibold">{fk.from}</span>
                      <span className="text-slate-500 mx-2">&rarr;</span>
                      <span className="text-indigo-400 font-semibold">
                        {fk.table}({fk.to})
                      </span>
                    </div>
                    <div className="text-[10px] text-slate-500 mt-1">
                      Action ON DELETE: <span className="text-slate-300">{fk.on_delete}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
