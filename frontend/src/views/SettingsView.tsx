import React, { useState, useEffect } from 'react'
import {
  AlertTriangle,
  Check,
  Eye,
  EyeOff,
  Key,
  RotateCcw,
  Save,
  Sparkles,
  Zap,
} from 'lucide-react'
import { SettingsData } from '../types'
import { fetchSettings, resetDemoDatabase, updateSettings } from '../api'

interface SettingsViewProps {
  onRefreshAll: () => void
}

export const SettingsView: React.FC<SettingsViewProps> = ({ onRefreshAll }) => {
  const [settings, setSettings] = useState<SettingsData | null>(null)
  const [providerInput, setProviderInput] = useState('openai')
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [showApiKey, setShowApiKey] = useState(false)
  const [modelInput, setModelInput] = useState('gpt-4o-mini')
  const [baseUrlInput, setBaseUrlInput] = useState('https://api.openai.com/v1')
  const [modeInput, setModeInput] = useState<'offline' | 'live_ai'>('offline')
  const [isSaving, setIsSaving] = useState(false)
  const [isResetting, setIsResetting] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [showResetConfirm, setShowResetConfirm] = useState(false)

  useEffect(() => {
    fetchSettings()
      .then((data) => {
        setSettings(data)
        setModeInput(data.mode as 'offline' | 'live_ai')
        setProviderInput(data.llm_provider || 'openai')
        setModelInput(data.llm_model)
        setBaseUrlInput(data.llm_base_url)
      })
      .catch((err) => console.error(err))
  }, [])

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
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

      await updateSettings(payload)
      const updated = await fetchSettings()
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
    setIsResetting(true)
    setShowResetConfirm(false)
    setMessage(null)
    try {
      await resetDemoDatabase()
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
      {/* Settings Form Card */}
      <form onSubmit={handleSave} className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-6 shadow-xl">
        <div className="border-b border-slate-800 pb-4">
          <h3 className="text-sm font-bold text-white flex items-center space-x-2">
            <Zap className="w-4 h-4 text-indigo-400" />
            <span>Execution Engine Configuration</span>
          </h3>
          <p className="text-xs text-slate-400 mt-1">
            Explicitly choose between deterministic offline rule matching (no LLM reasoning) or Live AI LLM tool calling.
          </p>
        </div>

        {/* Mode Selector */}
        <div className="space-y-3">
          <label className="text-xs font-semibold text-slate-200">Execution Mode</label>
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
                Uses deterministic regex and keyword rules to invoke the 8 MCP tools without an external LLM key. Not LLM reasoning; still enforces stdio MCP execution and write confirmations.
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
                Connects to OpenAI, Anthropic Claude, Groq, or local Ollama to perform autonomous multi-step tool calling across discovered MCP schemas.
              </p>
            </div>
          </div>
        </div>

        {/* LLM Credentials Section */}
        <div className="border-t border-slate-800 pt-5 space-y-4">
          <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider flex items-center space-x-1.5">
            <Key className="w-3.5 h-3.5 text-indigo-400" />
            <span>LLM Provider Credentials (Live AI Mode)</span>
          </h4>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="space-y-1.5">
              <label className="text-[11px] text-slate-300 font-medium">Provider</label>
              <select
                value={providerInput}
                onChange={(e) => setProviderInput(e.target.value)}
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
                placeholder="gpt-4o-mini, claude-3-5-sonnet-20241022"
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

          <div className="space-y-1.5">
            <label className="text-[11px] text-slate-300 font-medium flex items-center justify-between">
              <span>API Key</span>
              <span className="text-[10px] font-mono">
                {settings?.llm_api_key_set ? (
                  <span className="text-emerald-400">Active Key: {settings.masked_api_key}</span>
                ) : settings?.llm_endpoint_configured ? (
                  <span className="text-sky-400">Local Endpoint Ready (No Key Required)</span>
                ) : (
                  <span className="text-slate-500">Not Configured</span>
                )}
              </span>
            </label>
            <div className="relative">
              <input
                type={showApiKey ? 'text' : 'password'}
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder={settings?.llm_api_key_set ? 'Enter new key to replace existing' : 'sk-...'}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-600 focus:outline-none focus:border-indigo-500 font-mono pr-10"
              />
              <button
                type="button"
                onClick={() => setShowApiKey(!showApiKey)}
                className="absolute right-3 top-2.5 text-slate-500 hover:text-slate-300"
              >
                {showApiKey ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              </button>
            </div>
            <p className="text-[10px] text-slate-500">
              API keys are stored exclusively in backend process memory or gitignored .env and are never returned unmasked to browser responses.
            </p>
          </div>
        </div>

        {/* Message Banner */}
        {message && (
          <div className="p-3 bg-indigo-950/60 border border-indigo-800/80 rounded-lg text-indigo-300 text-xs">
            {message}
          </div>
        )}

        {/* Save Button */}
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
        <div className="flex items-center space-x-2 text-rose-400">
          <AlertTriangle className="w-4 h-4" />
          <h3 className="text-xs font-bold uppercase tracking-wider">Demo Data Management</h3>
        </div>
        <p className="text-xs text-slate-300 leading-relaxed">
          Reset all tasks, projects, and junction records back to the verified seed dataset in{' '}
          <code className="text-indigo-300 font-mono">data/tasks.db</code>. Requires explicit confirmation.
        </p>

        {showResetConfirm ? (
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
        )}
      </div>
    </div>
  )
}
