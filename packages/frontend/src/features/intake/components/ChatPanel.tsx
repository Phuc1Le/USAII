import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import ReactMarkdown from "react-markdown"
import type { ChatMessage, ChatSession, OpenSessionRequest, Step, Task } from "../../../api"
import { apiFetch, streamChat } from "../../../api/client"
import type { ToolEvent } from "../../../api/client"

type ToolActivity = { id: string; name: string; status: "running" | "success" | "error" | "cancelled" | "interrupted" }
const toolNames: Record<string, string> = {
  web_search: "Web search",
  retrieve_step: "Read step details",
  retrieve_milestones: "Read project milestones",
  query_decisions: "Search project decisions",
}
const toolStatuses = { running: "Running…", success: "Completed", error: "Failed", cancelled: "Cancelled", interrupted: "Completion not confirmed" }

type Props = {
  projectId: string
  step: Step
  tasks: Task[]
  onClose: () => void
}

const seededSessionIds = new Set<string>()

function buildSeedMessage(step: Step, tasks: Task[]): string {
  const taskLines = tasks.length > 0
    ? tasks.map((task) => `- ${task.title}${task.detail ? `: ${task.detail}` : ""}`).join("\n")
    : "- No tasks loaded yet."

  return [
    "Apply this step to chat and help me move it forward.",
    "",
    `Step: ${step.title}`,
    `Description: ${step.description}`,
    "",
    "Tasks:",
    taskLines,
  ].join("\n")
}

export default function ChatPanel({ projectId, step, tasks, onClose }: Props) {
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [decisionIndices, setDecisionIndices] = useState<Set<number>>(new Set())
  const [input, setInput] = useState("")
  const [isLoading, setIsLoading] = useState(true)
  const [isStreaming, setIsStreaming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [toolActivity, setToolActivity] = useState<ToolActivity[]>([])
  const abortRef = useRef<AbortController | null>(null)
  const pendingRequest = useRef<{ sessionId: string; content: string; id: string } | null>(null)
  const bottomRef = useRef<HTMLDivElement | null>(null)

  const seedMessage = useMemo(() => buildSeedMessage(step, tasks), [step, tasks])
  const seedMessageRef = useRef(seedMessage)
  // Keep the latest context without restarting the session when tasks arrive.
  useEffect(() => { seedMessageRef.current = seedMessage }, [seedMessage])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages, toolActivity])

  const appendAssistantToken = useCallback((token: string) => {
    setMessages((prev) => {
      const next = [...prev]
      const last = next[next.length - 1]
      if (last?.role === "assistant") {
        next[next.length - 1] = { ...last, content: last.content + token }
      } else {
        next.push({ role: "assistant", content: token })
      }
      return next
    })
  }, [])

  const sendToChat = useCallback(async (id: string, content: string, showUserMessage = true) => {
    const trimmed = content.trim()
    if (!trimmed) return

    const previous = pendingRequest.current
    const request = previous?.sessionId === id && previous.content === trimmed
      ? previous : { sessionId: id, content: trimmed, id: crypto.randomUUID() }
    pendingRequest.current = request

    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setError(null)
    setIsStreaming(true)
    setToolActivity([])

    let targetIndex = -1
    setMessages((prev) => {
      const next = showUserMessage && request !== previous
        ? [...prev, { role: "user" as const, content: trimmed }, { role: "assistant" as const, content: "" }]
        : [...prev, { role: "assistant" as const, content: "" }]
      targetIndex = next.length - 1
      return next
    })

    try {
      await streamChat(id, {
        content: trimmed,
        requestId: request.id,
        signal: controller.signal,
        onToken: (token) => {
          if (!controller.signal.aborted) appendAssistantToken(token)
        },
        onToolEvent: (event: ToolEvent) => {
          if (controller.signal.aborted) return
          setToolActivity((previous) => {
            const activity: ToolActivity = {
              id: event.call_id,
              name: event.name,
              status: event.type === "tool_start" ? "running" : event.status,
            }
            const exists = previous.some((item) => item.id === activity.id)
            return exists
              ? previous.map((item) => item.id === activity.id ? activity : item)
              : [...previous, activity]
          })
        },
        onDecision: () => {
          if (controller.signal.aborted) return
          setDecisionIndices((prev) => new Set(prev).add(targetIndex))
        },
      })
      if (pendingRequest.current === request) pendingRequest.current = null
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Chat request failed")
        setMessages((prev) => prev[prev.length - 1]?.role === "assistant" ? prev.slice(0, -1) : prev)
        if (showUserMessage) setInput(trimmed)
      }
    } finally {
      if (!controller.signal.aborted) {
        setIsStreaming(false)
        setToolActivity((previous) => previous.map((item) =>
          item.status === "running" ? { ...item, status: "interrupted" } : item,
        ))
      }
    }
  }, [appendAssistantToken])

  useEffect(() => {
    let isActive = true

    async function openChat() {
      setIsLoading(true)
      setError(null)
      setToolActivity([])
      setSessionId(null)
      setMessages([])
      setDecisionIndices(new Set())
      setIsStreaming(false)

      try {
        const body: OpenSessionRequest = {
          project_id: projectId,
          scope_type: "step",
          scope_step_id: step.id,
        }
        const session = await apiFetch<ChatSession>("/chat/sessions", {
          method: "POST",
          body: JSON.stringify(body),
        })

        if (!isActive) return

        setSessionId(session.id)
        setMessages(session.messages)

        if (session.messages.length === 0 && !seededSessionIds.has(session.id)) {
          seededSessionIds.add(session.id)
          await sendToChat(session.id, seedMessageRef.current)
        }
      } catch (err) {
        if (isActive) {
          setError(err instanceof Error ? err.message : "Unable to open chat")
        }
      } finally {
        if (isActive) {
          setIsLoading(false)
        }
      }
    }

    void openChat()

    return () => {
      isActive = false
      abortRef.current?.abort()
    }
  }, [projectId, sendToChat, step.id])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!sessionId || isStreaming) return

    const content = input
    setInput("")
    await sendToChat(sessionId, content)
  }

  return (
    <section className="db-chat-panel" aria-label={`Chat for ${step.title}`}>
      <div className="db-chat-header">
        <div>
          <p className="db-chat-eyebrow">Step chat</p>
          <h3 className="db-chat-title">{step.title}</h3>
        </div>
        <button className="db-detail-btn" onClick={onClose} type="button">
          Close
        </button>
      </div>

      <div className="db-chat-messages">
        {isLoading && messages.length === 0 ? (
          <p className="db-chat-muted">Opening chat...</p>
        ) : (
          messages.map((message, index) => (
            <div key={`${message.role}-${index}`} className={`db-chat-message ${message.role}`}>
              <span className="db-chat-role">{message.role === "user" ? "You" : "Agent"}</span>
              {message.role === "assistant" ? (
                message.content
                  ? (
                    <>
                      <div className="db-chat-markdown"><ReactMarkdown>{message.content}</ReactMarkdown></div>
                      {decisionIndices.has(index) && (
                        <span className="db-chat-decision-badge">✓ Decision saved</span>
                      )}
                    </>
                  )
                  : isStreaming && index === messages.length - 1
                    ? <p className="db-chat-muted">Thinking...</p>
                    : null
              ) : (
                <p>{message.content}</p>
              )}
            </div>
          ))
        )}
        <div className="db-chat-tool-activity" role="status" aria-live="polite" aria-atomic="true">
          {toolActivity.length > 0 && <>
            <p className="db-chat-eyebrow">Latest response activity</p>
            <ul aria-label="Tool activity">
              {toolActivity.map((tool) => (
                <li key={tool.id}>
                  <span>{toolNames[tool.name] ?? tool.name}</span>
                  <span className="db-chat-tool-status">{toolStatuses[tool.status]}</span>
                </li>
              ))}
            </ul>
          </>}
        </div>
        <div ref={bottomRef} />
      </div>

      {error && <p className="db-chat-error" role="alert">{error}</p>}

      {!isLoading && !isStreaming && sessionId && (messages.length === 0 || messages.at(-1)?.role === "user") && (
        <div>
          <p className="db-chat-muted">The last message has no saved reply.</p>
          <button className="db-detail-btn" type="button" onClick={() => {
            setInput("")
            const pending = pendingRequest.current
            void sendToChat(sessionId, pending?.sessionId === sessionId
              ? pending.content
              : messages.length === 0 ? seedMessage : "Please answer my previous message.")
          }}>Retry unanswered message</button>
        </div>
      )}

      <form className="db-chat-form" onSubmit={handleSubmit}>
        <input
          className="db-chat-input"
          aria-label="Message your project assistant"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask a follow-up..."
          disabled={!sessionId || isStreaming}
        />
        <button className="primary-button" type="submit" disabled={!sessionId || isStreaming || !input.trim()}>
          {isStreaming ? "Sending..." : "Send"}
        </button>
      </form>
    </section>
  )
}
