import React, { useState, useEffect } from 'react'
import {
  AlertTriangle,
  Check,
  Key,
  Lock,
  RotateCcw,
  Save,
  Sparkles,
  Zap,
} from 'lucide-react'
import { SettingsData } from '../types'
import { fetchSettings, resetDemoDatabase, updateSettings } from '../api'

interface SettingsViewProps {
  adminToken: string
  onAdminTokenChange: (token: string) => void
  onRefreshAll: () => void
}

const PROVIDER_DEFAULTS: Record<string, { baseUrl: string; model: string }> = {
  openai: { baseUrl: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  anthropic: { baseUrl: 'https://api.anthropic.com/v1', model: 'claude-sonnet-5-5' },
  groq: { baseUrl: 'https://api.groq.com/openai/v1', model: 'llama-3.3-70b-versatile' },
  ollama: { baseUrl: 'http://localhost:11434/v1', model: 'llama3.1' },
  custom: { baseUrl: 'http://localhost:11434/v1', model: '' },
}

export const SettingsView: React.FC<SettingsViewProps> = ({
  adminToken,
  onAdminTokenChange,
  onRefreshAll,
}) => {
  const [settings, setSettings] = useState<SettingsData | null>(null)
  const [providerInput, setProviderInput] = useState('openai')
  const [adminTokenInput, setAdminTokenInput] = useState(adminToken)
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [modelInput, setModelInput] = useState('gpt-4o-mini')
  const [baseUrlInput, setBaseUrlInput] = useState('https://api.openai.com/v1')
  const [modeInput, setModeInput] = useState<'offline' | 'live_ai'>('offline')
  const [isSaving, setIsSaving] = useState(false)
  const [isResetting, setIsResetting] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [showResetConfirm, setShowResetConfirm] = useState(false)

  useEffect(() => {
    if (!adminToken.trim()) {
      return
    }
    fetchSettings(adminToken)
      .then((data) => {
        setSettings(data)
        setModeInput(data.mode as 'offline' | 'live_ai')
        setProviderInput(data.llm_provider || 'openai')
        setModelInput(data.llm_model)
        setBaseUrlInput(data.llm_base_url)
      })
      .catch((err) => setMessage(`Error: ${err.message}`))
  }, [adminToken])

  const effectiveSettings = adminToken.trim() ? settings : null

  const handleUnlockRead = async () => {
    const tok = adminTokenInput.trim()
    if (!tok) {
      setMessage('Error: Admin token (MCP_ADMIN_TOKEN) is required to view protected settings.')
      return
    }
    setMessage(null)
    try {
      const data = await fetchSettings(tok)
      setSettings(data)
      setModeInput(data.mode as 'offline' | 'live_ai')
      setProviderInput(data.llm_provider || 'openai')
      setModelInput(data.llm_model)
      setBaseUrlInput(data.llm_base_url)
      onAdminTokenChange(tok)
      setMessage('Admin settings unlocked.')
    } catch (err: any) {
      setMessage(`Error: ${err.message}`)
    }
  }

  const handleProviderChange = (nextProvider: string) => {
    setProviderInput(nextProvider)
    const defaults = PROVIDER_DEFAULTS[nextProvider]
    if (defaults) {
      setBaseUrlInput(defaults.baseUrl)
      setModelInput(defaults.model)
    }
    setApiKeyInput('')
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!adminTokenInput.trim()) {
      setMessage('Error: Admin token (MCP_ADMIN_TOKEN) is required to modify server settings.')
      return
    }
    setIsSaving(true)
    setMessage(null)

    try {
      const payload: Record<string, any> = {
        mode: modeInput,
        llm_provider: providerInput,
        llm_model: modelInput,
        llm_base_url: baseUrlInput,
      }
      if (apiKeyInput.trim()) {
        payload.llm_api_key = apiKeyInput.trim()
      }

      await updateSettings(payload, adminTokenInput.trim())
      onAdminTokenChange(adminTokenInput.trim())
      const updated = await fetchSettings(adminTokenInput.trim())
      setSettings(updated)
      setApiKeyInput('')
      setMessage('Settings saved successfully.')
      onRefreshAll()
    } catch (err: any) {
      setMessage(`Error: ${err.message}`)
    } finally {
      setIsSaving(false)
    }
  }

  const handleResetData = async () => {
    if (!adminTokenInput.trim()) {
      setMessage('Error: Admin token (MCP_ADMIN_TOKEN) is required to reset the database.')
      setShowResetConfirm(false)
      return
    }
    setIsResetting(true)
    setShowResetConfirm(false)
    setMessage(null)
    try {
      await resetDemoDatabase(adminTokenInput.trim())
      setMessage('Demo database successfully re-seeded with clean initial tasks & projects.')
      onRefreshAll()
    } catch (err: any) {
      setMessage(`Failed to reset: ${err.message}`)
    } finally {
      setIsResetting(false)
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <form onSubmit={handleSave} className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-6 shadow-xl">
        <div className="border-b border-slate-800 pb-4">
          <h3 className="text-sm font-bold text-white flex items-center space-x-2">
            <Zap className="w-4 h-4 text-indigo-400" />
            <span>Execution Engine Configuration</span>
          </h3>
          <p className="text-xs text-slate-400 mt-1">
            Provider credentials live in server-side <code className="font-mono text-indigo-300">.env</code> files. Modifying server configuration requires your local <code className="font-mono text-indigo-300">MCP_ADMIN_TOKEN</code>.
          </p>
        </div>

        {/* Mode Selector */}
        <div className="space-y-3">
          <label className="text-xs font-semibold text-slate-200">Default Execution Mode</label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div
              onClick={() => setModeInput('offline')}
              className={`p-4 rounded-xl border cursor-pointer transition-all ${
                modeInput === 'offline'
                  ? 'bg-indigo-600/15 border-indigo-500 text-white shadow-md'
                  : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-white">Offline Mode (Deterministic Rules)</span>
                {modeInput === 'offline' && <Check className="w-4 h-4 text-indigo-400" />}
              </div>
              <p className="text-[11px] text-slate-400 mt-1.5 leading-relaxed">
                Uses deterministic regex and keyword rules to invoke the 8 MCP tools without an external LLM key. Not LLM reasoning; enforces stdio MCP execution and write confirmations.
              </p>
            </div>

            <div
              onClick={() => setModeInput('live_ai')}
              className={`p-4 rounded-xl border cursor-pointer transition-all ${
                modeInput === 'live_ai'
                  ? 'bg-indigo-600/15 border-indigo-500 text-white shadow-md'
                  : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-white flex items-center space-x-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                  <span>Live AI Mode (LLM API)</span>
                </span>
                {modeInput === 'live_ai' && <Check className="w-4 h-4 text-indigo-400" />}
              </div>
              <p className="text-[11px] text-slate-400 mt-1.5 leading-relaxed">
                Connects via HTTPX to OpenAI, Anthropic Claude, Groq, or local Ollama to perform multi-step tool calling across discovered MCP schemas.
              </p>
            </div>
          </div>
        </div>

        {/* LLM Configuration */}
        <div className="border-t border-slate-800 pt-5 space-y-4">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider flex items-center space-x-1.5">
              <Key className="w-3.5 h-3.5 text-indigo-400" />
              <span>LLM Provider Settings</span>
            </h4>
            <span className="text-[10px] font-mono">
              {effectiveSettings?.credential_status === 'configured' ? (
                <span className="text-emerald-400">Server Credential: Configured (Masked)</span>
              ) : effectiveSettings?.llm_endpoint_configured ? (
                <span className="text-sky-400">Local Endpoint Active (No Key Set)</span>
              ) : !adminToken.trim() ? (
                <span className="text-amber-400">Locked (Unlock with MCP_ADMIN_TOKEN)</span>
              ) : (
                <span className="text-slate-500">Credential: Not Set</span>
              )}
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium">Provider</label>
              <select
                value={providerInput}
                onChange={(e) => handleProviderChange(e.target.value)}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-indigo-500 font-mono"
              >
                <option value="openai">openai</option>
                <option value="anthropic">anthropic</option>
                <option value="groq">groq</option>
                <option value="ollama">ollama (local)</option>
                <option value="custom">custom</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium">Model Name</label>
              <input
                type="text"
                value={modelInput}
                onChange={(e) => setModelInput(e.target.value)}
                placeholder="gpt-4o-mini, claude-sonnet-5-5"
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium">API Base URL</label>
              <input
                type="text"
                value={baseUrlInput}
                onChange={(e) => setBaseUrlInput(e.target.value)}
                placeholder="https://api.openai.com/v1"
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium">
                New Provider API Key (optional; cleared if provider changes)
              </label>
              <input
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder="Enter key only if rotating/updating provider"
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium flex items-center space-x-1">
                <Lock className="w-3 h-3 text-amber-400" />
                <span>Local Admin Token (required to view &amp; save settings)</span>
              </label>
              <div className="flex space-x-2">
                <input
                  type="password"
                  value={adminTokenInput}
                  onChange={(e) => setAdminTokenInput(e.target.value)}
                  placeholder="Paste MCP_ADMIN_TOKEN"
                  className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono"
                />
                <button
                  type="button"
                  onClick={handleUnlockRead}
                  className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700"
                >
                  Unlock Settings
                </button>
              </div>
            </div>
          </div>
        </div>

        {message && (
          <div className="p-3 bg-indigo-950/60 border border-indigo-800/80 rounded-lg text-indigo-300 text-xs">
            {message}
          </div>
        )}

        <div className="flex justify-end border-t border-slate-800 pt-4">
          <button
            type="submit"
            disabled={isSaving}
            className="px-5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-md shadow-indigo-600/30 transition-all disabled:opacity-50"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{isSaving ? 'Saving...' : 'Save Configuration'}</span>
          </button>
        </div>
      </form>

      {/* Danger Zone: Reset Database Card */}
      <div className="bg-slate-900 border border-rose-900/40 rounded-xl p-6 space-y-4 shadow-xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center space-x-2 text-rose-400">
            <AlertTriangle className="w-4 h-4" />
            <h3 className="text-xs font-bold uppercase tracking-wider">Demo Data Management</h3>
          </div>
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-400">
            {effectiveSettings
              ? effectiveSettings.allow_demo_reset
                ? 'ALLOW_DEMO_RESET=true'
                : 'Disabled (ALLOW_DEMO_RESET=false)'
              : 'Locked (ALLOW_DEMO_RESET=false default)'}
          </span>
        </div>

        <p className="text-xs text-slate-300 leading-relaxed">
          Resetting the database is disabled by default (<code className="text-indigo-300 font-mono">ALLOW_DEMO_RESET=false</code>) and requires both <code className="text-indigo-300 font-mono">MCP_ADMIN_TOKEN</code> and explicit confirmation.
        </p>

        {effectiveSettings?.allow_demo_reset ? (
          showResetConfirm ? (
            <div className="p-4 bg-slate-950 rounded-xl border border-rose-800/80 space-y-3">
              <p className="text-xs text-rose-300 font-semibold">
                Are you sure? This will replace current SQLite records with the clean initial seed dataset.
              </p>
              <div className="flex space-x-2">
                <button
                  type="button"
                  onClick={handleResetData}
                  disabled={isResetting}
                  className="px-4 py-1.5 bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold rounded-lg shadow-md transition-all"
                >
                  {isResetting ? 'Resetting...' : 'Yes, Reset Database'}
                </button>
                <button
                  type="button"
                  onClick={() => setShowResetConfirm(false)}
                  className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs rounded-lg"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setShowResetConfirm(true)}
              className="px-4 py-2 bg-slate-800 hover:bg-rose-950/60 hover:text-rose-300 hover:border-rose-800 text-slate-300 text-xs font-semibold rounded-lg border border-slate-700 transition-all flex items-center space-x-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5 text-rose-400" />
              <span>Reset Demo Database to Initial State</span>
            </button>
          )
        ) : null}
      </div>
    </div>
  )
}
