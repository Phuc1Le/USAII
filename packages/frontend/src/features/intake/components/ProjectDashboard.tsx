import { useCallback, useEffect, useRef, useState } from "react"
import type { Project, Step, Task } from "../../../api"
import { apiFetch } from "../../../api/client"
import ChatPanel from "./ChatPanel"
import "../IntakeFlow.css"
import "../../project/Dashboard.css"

type Props = {
  projects: Project[]
  selectedProject: Project | null
  onSelectProject: (p: Project) => void
  onBackHome: () => void
  onProjectsUpdated?: (projects: Project[]) => void
}

type LockAlert = { stepId: string; stepTitle: string; depNames: string[] } | null
const CARDS_PER_PAGE = 3

function getDayLabel(steps: Step[], idx: number): string {
  const step = steps[idx]
  const base = steps[0]?.intended_start
  if (!step?.intended_start || !base) return `Day ${idx * 7}`
  const days = Math.round(
    (new Date(step.intended_start).getTime() - new Date(base).getTime()) / 86400000,
  )
  return `Day ${days}`
}

export default function ProjectDashboard({
  projects: propProjects,
  selectedProject: propSelected,
  onSelectProject,
  onBackHome,
  onProjectsUpdated,
}: Props) {
  const [allProjects, setAllProjects] = useState<Project[]>(propProjects)
  const selectedProject = allProjects.find((p) => p.id === propSelected?.id) ?? null
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [needsRefresh, setNeedsRefresh] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const savingRef = useRef(false)
  const mounted = useRef(false)
  const [loadedSteps, setLoadedSteps] = useState<Set<string>>(() => new Set())
  const [taskErrors, setTaskErrors] = useState<Record<string, string>>({})
  const [offset, setOffset] = useState(0)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [proceededSteps, setProceededSteps] = useState<Set<string>>(() => new Set())
  const [lockAlert, setLockAlert] = useState<LockAlert>(null)
  const [chatStepId, setChatStepId] = useState<string | null>(null)
  const lockDialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (lockAlert) lockDialog.current?.showModal()
  }, [lockAlert])
  const writesDisabled = loading || saving || needsRefresh
  const completedIds = new Set(allProjects.filter((p) => p.status === "completed").map((p) => p.id))

  const refreshProjects = useCallback(async () => {
    const fetched = await apiFetch<Project[]>("/projects")
    if (!mounted.current) return
    setAllProjects(fetched)
    setTaskErrors({})
    onProjectsUpdated?.(fetched)
    setNeedsRefresh(false)
    setSaveError(null)
  }, [onProjectsUpdated])

  useEffect(() => {
    mounted.current = true
    let active = true
    // Always reload on mount, even if sessionStorage supplied a cached project.
    apiFetch<Project[]>("/projects").then((fetched) => {
      if (!active) return
      setAllProjects(fetched)
      onProjectsUpdated?.(fetched)
    }).catch(() => {
      if (!active) return
      setSaveError("Couldn't load saved progress. Please refresh before making changes.")
      setNeedsRefresh(true)
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false; mounted.current = false }
  }, [onProjectsUpdated])

  useEffect(() => {
    if (loading || !expandedId) return
    const step = selectedProject?.steps.find((s) => s.id === expandedId)
    if (!step || loadedSteps.has(expandedId) || step.tasks.length || taskErrors[expandedId]) return
    let active = true
    apiFetch<Task[]>(`/steps/${expandedId}/tasks`).then((tasks) => {
      if (!active) return
      setAllProjects((prev) => prev.map((p) => ({ ...p,
        steps: p.steps.map((s) => s.id === expandedId ? { ...s, tasks } : s),
      })))
      setLoadedSteps((prev) => new Set(prev).add(expandedId))
    }).catch((error: unknown) => {
      if (!active) return
      setTaskErrors((prev) => ({ ...prev, [expandedId]: error instanceof Error ? error.message : "Please try again." }))
    })
    return () => { active = false }
  }, [loading, expandedId, selectedProject?.steps, loadedSteps, taskErrors])

  async function reloadProgress() {
    if (savingRef.current) return
    savingRef.current = true
    setSaving(true)
    try { await refreshProjects() }
    catch { if (mounted.current) setSaveError("Couldn't reload saved progress. Please try again.") }
    finally { savingRef.current = false; if (mounted.current) setSaving(false) }
  }

  async function saveChange(path: string, body: object): Promise<boolean> {
    if (savingRef.current || writesDisabled) return false
    savingRef.current = true
    setSaving(true)
    setSaveError(null)
    let saved = false
    try {
      await apiFetch(path, { method: "PATCH", body: JSON.stringify(body) })
      saved = true
      if (!mounted.current) return false
      await refreshProjects()
      return true
    } catch (error) {
      if (mounted.current) {
        setSaveError(saved ? "Saved, but couldn't reload progress. Refresh to see the latest state."
          : `Couldn't confirm the change. ${error instanceof Error ? error.message : "Please try again."}`)
        setNeedsRefresh(true)
      }
      return false
    } finally {
      savingRef.current = false
      if (mounted.current) setSaving(false)
    }
  }

  function displayName(project: Project): string {
    const idx = allProjects.findIndex((p) => p.id === project.id)
    return idx === -1 ? project.title : `Project ${idx + 1}`
  }

  async function toggleProjectComplete(p: Project) {
    await saveChange(`/projects/${p.id}`, { status: p.status === "completed" ? "active" : "completed" })
  }

  function stepStatus(step: Step): Step["status"] { return step.status }

  function isStepLocked(step: Step): boolean {
    return !proceededSteps.has(step.id) && step.depends_on.some((id) =>
      steps.some((s) => s.id === id && s.status !== "done"))
  }

  function getBlockingDepNames(step: Step): string[] {
    return steps.filter((s) => step.depends_on.includes(s.id) && s.status !== "done").map((s) => s.title)
  }

  function allTasksDone(step: Step): boolean {
    return step.tasks.length > 0 && step.tasks.every((t) => t.status === "done")
  }

  function isStepMarkedDone(step: Step): boolean { return stepStatus(step) === "done" }
  function isStepComplete(step: Step): boolean { return isStepMarkedDone(step) }

  function toggleTask(taskId: string) {
    const task = steps.flatMap((s) => s.tasks).find((t) => t.id === taskId)
    if (task) void saveChange(`/tasks/${taskId}`, { status: task.status === "done" ? "todo" : "done" })
  }

  async function markStepDone(step: Step) {
    if (!await saveChange(`/steps/${step.id}`, { status: "done" }) || !mounted.current) return
    const nextIndex = steps.findIndex((s) => s.id === step.id) + 1
    if (nextIndex < steps.length) {
      setOffset(Math.max(0, Math.min(nextIndex, steps.length - CARDS_PER_PAGE)))
      setExpandedId(steps[nextIndex].id)
      setChatStepId(null)
    }
  }

  function proceedAnyway() {
    if (!lockAlert) return
    setProceededSteps((prev) => new Set(prev).add(lockAlert.stepId))
    setExpandedId(lockAlert.stepId)
    setLockAlert(null)
  }

  // ── Derived ──

  const project = selectedProject
  const steps = [...(project?.steps ?? [])].sort((a, b) => a.order_index - b.order_index || a.id.localeCompare(b.id))
  const milestones = project?.milestones ?? []
  const visibleSteps = steps.slice(offset, offset + CARDS_PER_PAGE)
  const expandedStep = steps.find((s) => s.id === expandedId) ?? null
  const expandedTasks = expandedStep?.tasks ?? []

  /* ── No project ── */
  if (!project) {
    return (
      <main className="idea-shell">
        <section className="hero-stage">
          <div className="form-panel" style={{ textAlign: "center", maxWidth: 560 }}>
            <span className="eyebrow">Dashboard</span>
            <h1 style={{ fontSize: "clamp(32px,4vw,54px)", margin: 0 }}>{loading ? "Loading projects..." : "No project selected."}</h1>
            {saveError ? <div role="alert">
              <p className="error-text">{saveError}</p>
              <button type="button" className="secondary-button" disabled={saving} onClick={reloadProgress}>Refresh progress</button>
            </div> : !loading && <p style={{ marginTop: 16 }}>Create a project from the home flow first.</p>}
            <div className="panel-actions" style={{ marginTop: 24 }}>
              <button className="primary-button" onClick={onBackHome}>Back home</button>
            </div>
          </div>
        </section>
      </main>
    )
  }

  /* ── Dashboard ── */
  return (
    <div className="db-shell">
      {/* Sidebar */}
      <aside className="db-sidebar">
        <div className="db-sidebar-top">
          <span className="db-sidebar-app-name">Workspace</span>
          <button className="db-detail-btn" onClick={onBackHome}>+ New project</button>
        </div>

        <div className="db-sidebar-section-header">
          <span className="db-sidebar-label">Projects</span>
          <span className="db-sidebar-label">{allProjects.length}</span>
        </div>

        <ul className="db-project-list">
          {allProjects.map((p: Project) => (
            <li key={p.id} className={`db-project-item ${p.id === project.id ? "active" : ""}`}>
              <button
                className={`db-project-icon-btn${completedIds.has(p.id) ? " completed" : ""}`}
                title={completedIds.has(p.id) ? "Mark active" : "Mark complete"}
                aria-label={`${completedIds.has(p.id) ? "Mark active" : "Mark complete"}: ${displayName(p)}`}
                aria-pressed={completedIds.has(p.id)}
                disabled={writesDisabled}
                onClick={() => toggleProjectComplete(p)}
              >{completedIds.has(p.id) ? "✓" : "○"}</button>
              <button className="db-project-name" aria-current={p.id === project.id ? "page" : undefined} onClick={() => onSelectProject(p)}>
                {displayName(p)}
              </button>
            </li>
          ))}
        </ul>
      </aside>

      {/* Main content */}
      <main id="main-content" tabIndex={-1} className="db-main">
        <div className="db-page-heading">
          <div><span className="eyebrow">{project.category} / Roadmap</span><h1 className="db-project-title">{displayName(project)}</h1><p>{project.idea}</p></div>
          <span className="status-badge">{project.status === "completed" ? "Completed" : "In progress"}</span>
        </div>
        <div className="db-summary">
          <div><span>Selected goal</span><strong>{project.goal}</strong></div>
          <div><span>Steps complete</span><strong>{steps.filter((s) => s.status === "done").length} / {steps.length}</strong></div>
          <div><span>Milestones reached</span><strong>{milestones.filter((m) => m.achieved_at).length} / {milestones.length}</strong></div>
        </div>
        <div className="db-section-heading"><h2>Project roadmap</h2><span>Steps {steps.length ? offset + 1 : 0}–{Math.min(offset + CARDS_PER_PAGE, steps.length)} of {steps.length}</span></div>
        {(loading || saving) && <p role="status">{loading ? "Loading saved progress..." : "Saving and refreshing..."}</p>}
        {saveError && <div role="alert" className="error-text">
          <p>{saveError}</p>
          <button type="button" className="secondary-button" disabled={saving} onClick={reloadProgress}>Refresh progress</button>
        </div>}

        {/* Slider: timeline + cards + arrows */}
        <div className="db-slider-wrap">
          <button
            className="db-arrow"
            aria-label="Previous steps"
            onClick={() => setOffset((o) => Math.max(0, o - 1))}
            disabled={offset === 0}
          >←</button>

          <div className="db-cards-column">
            {/* Timeline */}
            <div className="db-timeline">
              <div className="db-timeline-line" />
              {visibleSteps.map((step, i) => {
                const pct = visibleSteps.length === 1
                  ? "50%"
                  : `${(i / (visibleSteps.length - 1)) * 100}%`
                return (
                  <div key={step.id} className="db-timeline-marker" style={{ left: pct }}>
                    <span className="db-timeline-label">{getDayLabel(steps, offset + i)}</span>
                    <button
                      className={`db-timeline-step${isStepComplete(step) ? " complete" : ""}`}
                      aria-label={`Open step ${step.order_index}: ${step.title}${isStepComplete(step) ? " (complete)" : ""}`}
                      aria-expanded={expandedId === step.id}
                      onClick={() => setExpandedId(step.id)}
                    >{isStepComplete(step) ? "✓" : step.order_index}</button>
                  </div>
                )
              })}
            </div>

            {/* Step cards */}
            <div className="db-cards">
              {visibleSteps.map((step) => {
                const locked = isStepLocked(step)
                const done = isStepComplete(step)
                const active = step.id === expandedId
                return (
                  <button
                    type="button"
                    key={step.id}
                    className={`db-step-card${done ? " step-done" : ""}${active ? " step-active" : ""}`}
                    aria-expanded={active}
                    onClick={() => {
                      if (locked) {
                        setLockAlert({ stepId: step.id, stepTitle: step.title, depNames: getBlockingDepNames(step) })
                        return
                      }
                      setExpandedId((prev) => (prev === step.id ? null : step.id))
                    }}
                  >
                    <span className="db-card-meta"><span>STEP {String(step.order_index).padStart(2, "0")}</span><span>{done ? "✓ Complete" : locked ? "Dependency pending" : "Ready"}</span></span>
                    <span className="db-card-title">{step.title}</span>
                    <span className="db-card-desc">{step.description}</span>
                    <span className="db-card-footer">{active ? "Hide tasks" : "View tasks"}<span aria-hidden="true">{active ? "−" : "+"}</span></span>
                  </button>
                )
              })}
            </div>
          </div>

          <button
            className="db-arrow"
            aria-label="Next steps"
            onClick={() => setOffset((o) => Math.min(steps.length - CARDS_PER_PAGE, o + 1))}
            disabled={offset + CARDS_PER_PAGE >= steps.length}
          >→</button>
        </div>

        {/* Task panel for expanded step */}
        {expandedStep && (
          <section className="db-task-panel" aria-label={`Tasks for ${expandedStep.title}`}><div className="db-section-heading"><h2>{expandedStep.title}</h2><span>{expandedTasks.filter((t) => t.status === "done").length} / {expandedTasks.length} tasks done</span></div>
            {taskErrors[expandedStep.id] ? (
              <div>
                <p className="error-text" role="alert">
                  Couldn’t load tasks. {taskErrors[expandedStep.id]}
                </p>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => setTaskErrors((prev) => {
                    const next = { ...prev }
                    delete next[expandedStep.id]
                    return next
                  })}
                >
                  Retry tasks
                </button>
              </div>
            ) : expandedTasks.length === 0 ? (
              <p style={{ color: "var(--muted)", margin: 0, fontSize: 15 }}>
                {!loadedSteps.has(expandedStep.id) ? "Loading tasks…" : "No tasks yet for this step."}
              </p>
            ) : (
              expandedTasks.map((task, index) => {
                const done = task.status === "done"
                return (
                  // Bug fix: onClick only on the checkbox, not the whole row
                  <div key={task.id} className={`db-task-item${done ? " task-done" : ""}`}>
                    <div className="db-task-number" aria-hidden="true">{index + 1}</div>
                    <div className="db-task-copy">
                      <span className="db-task-title">{task.title}</span>
                      {task.detail.trim() && (
                        <p className="db-task-detail">{task.detail}</p>
                      )}
                    </div>
                    <button
                      className={`db-checkbox${done ? " checked" : ""}`}
                      role="checkbox"
                      aria-checked={done}
                      aria-label={task.title}
                      disabled={writesDisabled}
                      onClick={() => toggleTask(task.id)}
                    >{done && "✓"}</button>
                  </div>
                )
              })
            )}

            {/* Show "Mark step as complete" only when all tasks are ticked */}
            {expandedStep && allTasksDone(expandedStep) && !isStepMarkedDone(expandedStep) && (
              <div className="db-task-actions" style={{ justifyContent: "space-between" }}>
                <button
                  className="primary-button"
                  disabled={writesDisabled}
                  onClick={() => markStepDone(expandedStep)}
                >
                  Mark step as complete
                </button>
                <button className="secondary-button" onClick={() => setChatStepId(expandedStep.id)}>
                  Discuss this step
                </button>
              </div>
            )}
            {!(expandedStep && allTasksDone(expandedStep) && !isStepMarkedDone(expandedStep)) && (
              <div className="db-task-actions">
                <button className="primary-button" onClick={() => setChatStepId(expandedStep.id)}>
                  Discuss this step
                </button>
              </div>
            )}
            {chatStepId === expandedStep.id && (
              <ChatPanel
                projectId={project.id}
                step={expandedStep}
                tasks={expandedTasks}
                onClose={() => setChatStepId(null)}
              />
            )}
          </section>
        )}
      </main>

      {/* Lock alert modal */}
      {lockAlert && (
        <dialog ref={lockDialog} className="db-modal" aria-labelledby="lock-title" onCancel={() => setLockAlert(null)}>
          <div className="db-modal-content">
            <h2 id="lock-title" className="db-modal-title">Complete dependencies first</h2>
            <p className="db-modal-body">
              You should complete{" "}
              <strong>{lockAlert.depNames.map((n) => `"${n}"`).join(", ")}</strong>{" "}
              before moving on with <strong>"{lockAlert.stepTitle}"</strong>.
            </p>
            <div className="db-modal-actions">
              <button className="secondary-button" onClick={() => setLockAlert(null)}>Cancel</button>
              <button className="primary-button" onClick={proceedAnyway}>Proceed anyway</button>
            </div>
          </div>
        </dialog>
      )}
    </div>
  )
}
