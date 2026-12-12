import React, { useState, useRef, useEffect } from 'react'
import {
  Bot,
  Send,
  Sparkles,
  Terminal,
  User,
  SearchCode,
  AlertCircle,
  ShieldAlert,
  CheckCircle2,
  XCircle,
} from 'lucide-react'
import { ChatMessage, ExecutionRecord, PendingApproval } from '../types'
import { approvePendingWrite, rejectPendingWrite, sendChatMessage } from '../api'

interface ChatViewProps {
  onInspectExecution: (exec: ExecutionRecord) => void
  activeMode: string
  onSwitchMode: (mode: string) => void
  onToolExecuted: () => void
}

export const ChatView: React.FC<ChatViewProps> = ({
  onInspectExecution,
  activeMode,
  onSwitchMode,
  onToolExecuted,
}) => {
  const [messages, setMessages] = useState<ChatMessage[]>(() => [
    {
      id: 'welcome',
      role: 'assistant',
      content:
        'Hello! I am your **MCP Agent Assistant**. I execute 8 structured SQLite database tools over MCP stdio.\n\n' +
        'Protected write operations (`create_task`, `update_task_status`) require explicit server-side confirmation before modifying SQLite.\n\n' +
        'Try asking:\n' +
        '- **"Show all pending tasks"**\n' +
        '- **"Give me a task summary"**\n' +
        '- **"Search tasks for kubernetes"**\n' +
        '- **"List all projects"**\n' +
        '- **"Create task called API Gateway with priority high"** *(requires approval)*\n' +
        '- **"Update task 1 status to completed"** *(requires approval)*',
      timestamp: new Date().toISOString(),
    },
  ])
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [resolvingId, setResolvingId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const chatEndRef = useRef<HTMLDivElement>(null)

  const quickPrompts = [
    'Show all tasks',
    'Give me a summary of tasks',
    'List all projects',
    'Search tasks for "kubernetes"',
    'Create task "Deploy Production V2" priority high',
    'Update task 1 status to in_progress',
  ]

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isLoading, resolvingId])

  const handleSend = async (messageText?: string) => {
    const textToSend = messageText || input
    if (!textToSend.trim() || isLoading) return

    setError(null)
    const newMsg: ChatMessage = {
      id: `user_${Date.now()}`,
      role: 'user',
      content: textToSend.trim(),
      timestamp: new Date().toISOString(),
    }

    setMessages((prev) => [...prev, newMsg])
    setInput('')
    setIsLoading(true)

    try {
      const historyPayload = messages
        .filter((m) => m.id !== 'welcome')
        .map((m) => ({ role: m.role, content: m.content }))

      const responseData = await sendChatMessage(textToSend, activeMode, historyPayload)

      const assistantMsg: ChatMessage = {
        id: `assistant_${Date.now()}`,
        role: 'assistant',
        content: responseData.response,
        timestamp: new Date().toISOString(),
        mode: responseData.mode,
        status: responseData.status,
        tool_name: responseData.tool_name,
        arguments: responseData.arguments,
        execution: responseData.execution,
        all_executions: responseData.all_executions,
        pending_approval: responseData.pending_approval,
      }

      setMessages((prev) => [...prev, assistantMsg])
      onToolExecuted()
    } catch (err: any) {
      setError(err.message || 'Error communicating with agent')
    } finally {
      setIsLoading(false)
    }
  }

  const handleApprovalDecision = async (
    msgId: string,
    approval: PendingApproval,
    approve: boolean
  ) => {
    if (resolvingId) return
    setResolvingId(approval.approval_id)
    setError(null)

    try {
      const res = approve
        ? await approvePendingWrite(approval.approval_id, approval.args_digest)
        : await rejectPendingWrite(approval.approval_id, 'Rejected by user in AI Chat')

      // Mark the inline pending approval card as resolved on the original message
      setMessages((prev) =>
        prev.map((m) =>
          m.id === msgId
            ? {
                ...m,
                pending_approval: {
                  ...approval,
                  status: approve ? 'executed' : 'rejected',
                },
              }
            : m
        )
      )

      const followupMsg: ChatMessage = {
        id: `assistant_approval_${Date.now()}`,
        role: 'assistant',
        content: res.response,
        timestamp: new Date().toISOString(),
        mode: res.mode,
        status: res.status,
        tool_name: res.tool_name,
        arguments: res.arguments,
        execution: res.execution,
        all_executions: res.all_executions,
        pending_approval: res.pending_approval,
      }

      setMessages((prev) => [...prev, followupMsg])
      onToolExecuted()
    } catch (err: any) {
      setError(err.message || 'Failed to process approval decision')
    } finally {
      setResolvingId(null)
    }
  }

  return (
    <div className="flex flex-col h-[calc(100vh-8.5rem)] bg-slate-900 border border-slate-800 rounded-xl overflow-hidden shadow-xl">
      {/* Chat Sub-Header / Mode Switcher */}
      <div className="px-5 py-3 bg-slate-950 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center space-x-2">
          <Bot className="w-5 h-5 text-indigo-400" />
          <span className="text-xs font-semibold text-white">Agent Execution Session</span>
          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-950/60 text-amber-300 border border-amber-800/50">
            Write Approval Gate Active
          </span>
        </div>

        {/* Execution Mode Selector */}
        <div className="flex items-center space-x-1.5 bg-slate-900 p-1 rounded-lg border border-slate-800 text-xs">
          <button
            onClick={() => onSwitchMode('offline')}
            className={`px-3 py-1 rounded font-medium transition-all ${
              activeMode === 'offline'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Offline Mode (Deterministic Rules)
          </button>
          <button
            onClick={() => onSwitchMode('live_ai')}
            className={`px-3 py-1 rounded font-medium transition-all ${
              activeMode === 'live_ai'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Live AI Mode (LLM API)
          </button>
        </div>
      </div>

      {/* Messages Stream */}
      <div className="flex-1 overflow-y-auto p-5 space-y-4">
        {messages.map((msg) => {
          const executionsList =
            msg.all_executions && msg.all_executions.length > 0
              ? msg.all_executions
              : msg.execution
              ? [msg.execution]
              : []

          return (
            <div
              key={msg.id}
              className={`flex items-start space-x-3 ${
                msg.role === 'user' ? 'justify-end' : 'justify-start'
              }`}
            >
              {msg.role === 'assistant' && (
                <div className="w-8 h-8 rounded-lg bg-indigo-600/20 border border-indigo-500/40 text-indigo-400 flex items-center justify-center shrink-0">
                  <Bot className="w-4 h-4" />
                </div>
              )}

              <div
                className={`max-w-[85%] rounded-xl p-4 text-xs leading-relaxed ${
                  msg.role === 'user'
                    ? 'bg-indigo-600 text-white shadow-md'
                    : 'bg-slate-950 border border-slate-800 text-slate-200'
                }`}
              >
                {/* Multi-step / Single-step Tool Executions Display */}
                {executionsList.length > 0 && (
                  <div className="mb-3 space-y-2">
                    {executionsList.length > 1 && (
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-indigo-300">
                        Multi-Step MCP Execution ({executionsList.length} calls)
                      </div>
                    )}
                    {executionsList.map((exec, idx) => (
                      <div
                        key={exec.execution_id || idx}
                        className="p-2.5 rounded-lg bg-slate-900 border border-slate-800 space-y-1.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center space-x-2">
                            <span className="text-[10px] font-mono text-slate-500">
                              #{idx + 1}
                            </span>
                            <Terminal className="w-3.5 h-3.5 text-indigo-400" />
                            <span className="font-mono text-[11px] font-semibold text-indigo-300">
                              {exec.tool_name}
                            </span>
                            <span
                              className={`text-[9px] font-mono px-1.5 py-0.5 rounded ${
                                exec.status === 'success'
                                  ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/40'
                                  : 'bg-rose-950 text-rose-400 border border-rose-800/40'
                              }`}
                            >
                              {exec.status.toUpperCase()}
                            </span>
                            <span className="text-[10px] text-slate-500 font-mono">
                              ({exec.duration_ms}ms)
                            </span>
                          </div>

                          <button
                            onClick={() => onInspectExecution(exec)}
                            className="inline-flex items-center space-x-1 px-2 py-0.5 rounded bg-emerald-950 hover:bg-emerald-900 text-emerald-400 text-[10px] font-semibold border border-emerald-800/50 transition-colors"
                          >
                            <SearchCode className="w-3 h-3" />
                            <span>Inspect JSON-RPC</span>
                          </button>
                        </div>

                        <div className="text-[10px] font-mono text-slate-400 truncate">
                          Args: {JSON.stringify(exec.arguments || {})}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Inline Pending Approval Prompt */}
                {msg.pending_approval && msg.pending_approval.status === 'pending' && (
                  <div className="mb-3 p-3.5 rounded-xl bg-amber-950/30 border border-amber-700/60 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center space-x-2 text-amber-300 font-semibold">
                        <ShieldAlert className="w-4 h-4 text-amber-400" />
                        <span>Confirmation Required: Protected Write</span>
                      </div>
                      <span className="text-[10px] font-mono text-amber-400/80">
                        {msg.pending_approval.approval_id}
                      </span>
                    </div>

                    <div className="text-[11px] text-slate-300">
                      Tool:{' '}
                      <code className="font-mono text-indigo-300 font-semibold">
                        {msg.pending_approval.tool_name}
                      </code>
                    </div>

                    <pre className="p-2 rounded bg-slate-900 border border-slate-800 text-[11px] font-mono text-slate-200 overflow-x-auto">
                      {JSON.stringify(msg.pending_approval.arguments, null, 2)}
                    </pre>

                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <button
                        type="button"
                        disabled={resolvingId === msg.pending_approval.approval_id}
                        onClick={() =>
                          handleApprovalDecision(msg.id, msg.pending_approval!, true)
                        }
                        className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition-colors disabled:opacity-50"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>Approve &amp; Execute Write</span>
                      </button>

                      <button
                        type="button"
                        disabled={resolvingId === msg.pending_approval.approval_id}
                        onClick={() =>
                          handleApprovalDecision(msg.id, msg.pending_approval!, false)
                        }
                        className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-rose-900/70 hover:bg-rose-800 text-rose-100 text-xs font-semibold border border-rose-700/60 transition-colors disabled:opacity-50"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>Reject</span>
                      </button>
                    </div>
                  </div>
                )}

                {msg.pending_approval && msg.pending_approval.status !== 'pending' && (
                  <div className="mb-2 text-[10px] font-mono text-slate-400 bg-slate-900 px-2 py-1 rounded border border-slate-800 inline-block">
                    Write Approval ({msg.pending_approval.tool_name}):{' '}
                    <span className="text-slate-200 uppercase">
                      {msg.pending_approval.status}
                    </span>
                  </div>
                )}

                {/* Message Content */}
                <div className="whitespace-pre-wrap">{msg.content}</div>

                {/* Timestamp & Mode tag */}
                <div
                  className={`mt-2 flex items-center justify-between text-[10px] ${
                    msg.role === 'user' ? 'text-indigo-200' : 'text-slate-500'
                  }`}
                >
                  <span>{new Date(msg.timestamp).toLocaleTimeString()}</span>
                  {msg.mode && (
                    <span className="font-mono bg-slate-900/60 px-1.5 py-0.5 rounded border border-slate-800 text-[9px]">
                      {msg.mode === 'offline' ? 'offline_rules' : msg.mode}
                    </span>
                  )}
                </div>
              </div>

              {msg.role === 'user' && (
                <div className="w-8 h-8 rounded-lg bg-slate-800 border border-slate-700 text-slate-300 flex items-center justify-center shrink-0">
                  <User className="w-4 h-4" />
                </div>
              )}
            </div>
          )
        })}

        {(isLoading || resolvingId) && (
          <div className="flex items-start space-x-3">
            <div className="w-8 h-8 rounded-lg bg-indigo-600/20 border border-indigo-500/40 text-indigo-400 flex items-center justify-center shrink-0 animate-pulse">
              <Bot className="w-4 h-4" />
            </div>
            <div className="bg-slate-950 border border-slate-800 rounded-xl p-3.5 flex items-center space-x-2 text-xs text-slate-400">
              <Sparkles className="w-4 h-4 text-indigo-400 animate-spin" />
              <span>
                {resolvingId
                  ? 'Executing approved MCP write & resuming workflow...'
                  : 'Processing request via MCP stdio session...'}
              </span>
            </div>
          </div>
        )}

        <div ref={chatEndRef} />
      </div>

      {/* Error Alert */}
      {error && (
        <div className="px-5 py-2 bg-rose-950/60 border-t border-rose-800/60 text-rose-300 text-xs flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 text-rose-400" />
            <span>{error}</span>
          </div>
          <button
            onClick={() => setError(null)}
            className="text-rose-400 hover:text-white font-bold text-xs"
          >
            ✕
          </button>
        </div>
      )}

      {/* Quick Prompts Bar */}
      <div className="px-5 py-2.5 bg-slate-950/80 border-t border-slate-800/80 overflow-x-auto flex items-center space-x-2">
        <span className="text-[10px] text-slate-500 uppercase font-semibold shrink-0">
          Suggestions:
        </span>
        {quickPrompts.map((prompt, idx) => (
          <button
            key={idx}
            onClick={() => handleSend(prompt)}
            className="shrink-0 px-2.5 py-1 rounded-full bg-slate-900 hover:bg-slate-800 text-slate-300 hover:text-white text-[11px] border border-slate-800 transition-colors"
          >
            {prompt}
          </button>
        ))}
      </div>

      {/* Input Box */}
      <div className="p-4 bg-slate-950 border-t border-slate-800">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            handleSend()
          }}
          className="flex items-center space-x-3"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Type natural-language instruction (e.g. 'Show pending tasks' or 'Create task ...')..."
            className="flex-1 bg-slate-900 border border-slate-800 rounded-xl px-4 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
          />
          <button
            type="submit"
            disabled={isLoading || !input.trim()}
            className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-md shadow-indigo-600/30 disabled:opacity-50 transition-all shrink-0"
          >
            <span>Send</span>
            <Send className="w-3.5 h-3.5" />
          </button>
        </form>
      </div>
    </div>
  )
}
