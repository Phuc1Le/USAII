import { useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import { useMutation } from "@tanstack/react-query"
import { apiFetch } from "../../api/client"
import type {
  ClarityAnswersRequest,
  ClarityResult,
  CreateProjectRequest,
  Goal,
  GoalsRequest,
  GoalsResponse,
  IntakeRequest,
  Project,
} from "../../api"
import ChoicePanel from "./components/ChoicePanel"
import ThinkingPanel from "./components/ThinkingPanel"
import { categories, descriptionOptions, fallbackDescriptions } from "./intakeOptions"
import type { IntakeStep } from "./types"
import "./IntakeFlow.css"

type IntakeFlowProps = {
  onProjectCreated: (project: Project) => void
}

// Show the server's actual reason rather than always blaming an unreachable
// backend — the failure is just as often Gemini quota, which port 8000 has
// nothing to do with.
function errorText(error: unknown): string {
  const message = error instanceof Error && error.message ? error.message : ""
  if (!message) return "Something went wrong. Please try again."
  if (message.includes("RESOURCE_EXHAUSTED") || message.startsWith("429")) {
    return "The AI service has reached a usage limit. Please try again later."
  }
  return message
}

export default function IntakeFlow({ onProjectCreated }: IntakeFlowProps) {
  const [step, setStep] = useState<IntakeStep>("landing")
  const stageRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (step === "landing") return
    const target = stageRef.current?.querySelector<HTMLElement>("input, textarea, h1, h2")
    if (target) {
      if (target.matches("h1, h2")) target.tabIndex = -1
      target.focus()
    }
  }, [step])
  const [category, setCategory] = useState("")
  const [description, setDescription] = useState("")
  const [idea, setIdea] = useState("")
  const [clarity, setClarity] = useState<ClarityResult | null>(null)
  const [goals, setGoals] = useState<GoalsResponse["goals"]>([])
  const [goalIdea, setGoalIdea] = useState("")
  const [selectedGoal, setSelectedGoal] = useState<Goal | null>(null)
  const [questionIndex, setQuestionIndex] = useState(0)
  const [answers, setAnswers] = useState<string[]>([])
  // keyed by question text so re-answering the same question (e.g. after going back) replaces
  // the prior entry instead of appending a duplicate
  const [confirmedAnswers, setConfirmedAnswers] = useState<Map<string, string>>(new Map())

  const createProjectMutation = useMutation({
    mutationFn: (payload: CreateProjectRequest) =>
      apiFetch<Project>("/projects", {
        method: "POST",
        body: JSON.stringify(payload),
    }),
    onMutate: () => setStep("projectThinking"),
    onSuccess: (result) => {
      onProjectCreated(result)
    },
    onError: () => setStep("goals"),
  })

  const goalsMutation = useMutation({
    mutationFn: async (payload: GoalsRequest) => {
      const result = await apiFetch<GoalsResponse>("/projects/goals", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      if (result.goals.length === 0) throw new Error("No goals were returned. Please try again.")
      return result
    },
    onMutate: () => {
      setGoals([])
      setSelectedGoal(null)
      createProjectMutation.reset()
      setStep("goalThinking")
    },
    onSuccess: (result) => {
      setGoals(result.goals)
      setSelectedGoal(result.goals[0] ?? null)
      setStep("goals")
    },
    onError: () => setStep("goalError"),
  })

  const answersMutation = useMutation({
    mutationFn: (payload: ClarityAnswersRequest) =>
      apiFetch<ClarityResult>("/projects/intake/answers", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onMutate: () => setStep("thinking"),
    onSuccess: (result) => {
      setClarity(result)
      if (result.needs_clarification && result.clarifying_questions.length > 0) {
        setQuestionIndex(0)
        setAnswers([])
        setStep("clarify")
        return
      }
      requestGoalSuggestions(result)
    },
    onError: () => setStep("clarify"),
  })

  const intakeMutation = useMutation({
    mutationFn: (payload: IntakeRequest) =>
      apiFetch<ClarityResult>("/projects/intake", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onMutate: () => setStep("thinking"),
    onSuccess: (result) => {
      setClarity(result)
      setQuestionIndex(0)
      setAnswers([])
      if (result.needs_clarification && result.clarifying_questions.length > 0) {
        setStep("clarify")
        return
      }
      requestGoalSuggestions(result)
    },
    onError: () => setStep("idea"),
  })

  const descriptions = useMemo(
    () => descriptionOptions[category] ?? fallbackDescriptions,
    [category]
  )

  const currentQuestion = clarity?.clarifying_questions[questionIndex]
  const progressLabel = step === "clarify" && clarity
    ? `Question ${questionIndex + 1} of ${clarity.clarifying_questions.length}`
    : undefined

  function submitCategory(value: string) {
    if (!value.trim()) return
    setCategory(value.trim())
    setDescription("")
    setStep("description")
  }

  function submitDescription(value: string) {
    if (!value.trim()) return
    setDescription(value.trim())
    setStep("idea")
  }

  function submitIdea(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!category.trim() || !description.trim() || !idea.trim()) return
    intakeMutation.mutate({
      category: category.trim(),
      description: description.trim(),
      idea: idea.trim(),
    })
  }

  function requestGoalSuggestions(result: ClarityResult | null = clarity) {
    const enrichedIdea = result?.enriched_idea?.trim()
    const ideaForGoals = enrichedIdea || idea.trim()
    setGoalIdea(ideaForGoals)
    // Goal failures have their own recovery screen; discard old assessment errors.
    answersMutation.reset()
    goalsMutation.mutate({
      category: category.trim(),
      description: description.trim(),
      idea: ideaForGoals,
    })
  }

  function submitClarifyingAnswers(skipIndex?: number) {
    if (!clarity) return
    const qaPairs = clarity.clarifying_questions
      .map((question, index) => ({
        question: question.question,
        answer: index === skipIndex ? "" : answers[index]?.trim() ?? "",
      }))
      .filter((qa) => qa.answer)
    // clarity gets overwritten with the re-assessed result in answersMutation's onSuccess,
    // so snapshot the actually-answered pairs here rather than re-deriving them later.
    // Re-keying on question text means resubmitting the same round (e.g. after going back
    // from the goals screen) replaces the prior answer instead of duplicating it.
    // Built synchronously (not via the setConfirmedAnswers updater) because the mutation
    // below needs the merged history in this same call, before React re-renders.
    const mergedAnswers = new Map(confirmedAnswers)
    for (const qa of qaPairs) mergedAnswers.set(qa.question, qa.answer)
    setConfirmedAnswers(mergedAnswers)
    if (qaPairs.length === 0) {
      requestGoalSuggestions()
      return
    }
    // symmetric to the reset in requestGoalSuggestions: a stale goals failure must not
    // linger behind a fresh answer submission
    goalsMutation.reset()
    answersMutation.mutate({
      category: category.trim(),
      idea: idea.trim(),
      previous_score: clarity.clarity_score,
      // every accumulated Q&A pair so far, not just this round's — the agent needs the
      // full history to re-score consistently instead of losing earlier rounds' context
      answers: Array.from(mergedAnswers, ([question, answer]) => ({ question, answer })),
    })
  }

  async function skipAssessment() {
    if (!clarity) return
    const qaPairs = clarity.clarifying_questions
      .slice(0, questionIndex)
      .map((question, index) => ({
        question: question.question,
        answer: answers[index]?.trim() ?? "",
      }))
    const mergedAnswers = new Map(confirmedAnswers)
    for (const qa of qaPairs) if (qa.answer) mergedAnswers.set(qa.question, qa.answer)
    setConfirmedAnswers(mergedAnswers)

    // this-round-only check on purpose: whether to re-assess at all still depends on
    // whether the user answered anything in *this* round, same as submitClarifyingAnswers
    const answered = qaPairs.filter((qa) => qa.answer)
    if (answered.length === 0) {
      requestGoalSuggestions()
      return
    }

    // Re-assess so enriched_idea picks up the already-answered questions, but unlike the
    // normal flow (answersMutation), always move on to goals afterward regardless of
    // needs_clarification — that's the whole point of "skip assessment".
    setStep("thinking")
    try {
      const result = await apiFetch<ClarityResult>("/projects/intake/answers", {
        method: "POST",
        body: JSON.stringify({
          category: category.trim(),
          idea: idea.trim(),
          previous_score: clarity.clarity_score,
          answers: Array.from(mergedAnswers, ([question, answer]) => ({ question, answer })),
        }),
      })
      setClarity(result)
      requestGoalSuggestions(result)
    } catch {
      requestGoalSuggestions()
    }
  }

  function goToNextQuestion() {
    if (!clarity) return
    const isLast = questionIndex >= clarity.clarifying_questions.length - 1
    if (isLast) {
      submitClarifyingAnswers()
      return
    }
    setQuestionIndex((index) => index + 1)
  }

  function skipQuestion() {
    if (!clarity) return
    const index = questionIndex
    setAnswers((current) => {
      const next = [...current]
      next[index] = ""
      return next
    })
    const isLast = index >= clarity.clarifying_questions.length - 1
    if (isLast) {
      submitClarifyingAnswers(index)
      return
    }
    setQuestionIndex((i) => i + 1)
  }

  function updateAnswer(value: string) {
    setAnswers((current) => {
      const next = [...current]
      next[questionIndex] = value
      return next
    })
  }

  function goBackFromGoals() {
    if (clarity?.clarifying_questions.length) {
      setQuestionIndex(clarity.clarifying_questions.length - 1)
      setStep("clarify")
      return
    }
    setStep("idea")
  }

  function createProject() {
    if (!selectedGoal) return
    const clarifyingAnswers = Array.from(confirmedAnswers, ([question, answer]) => ({ question, answer })).filter(
      (qa) => qa.answer,
    )
    createProjectMutation.mutate({
      category: category.trim(),
      description: description.trim(),
      idea: goalIdea || idea.trim(),
      goal: selectedGoal.title,
      complete_in: selectedGoal.complete_in,
      clarifying_answers: clarifyingAnswers,
    })
  }

  const clarityPercent = Math.round((clarity?.clarity_score ?? 0) * 100)

  return (
    <main id="main-content" tabIndex={-1} className="idea-shell">
      <section className="hero-stage" ref={stageRef}>
        {step === "landing" && (
          <div className="landing-copy">
            <span className="eyebrow">A clear path from idea to execution</span>
            <h1>Less guesswork.<br /><span>More forward.</span></h1>
            <p>Turn rough ideas into structured project roadmaps.</p>
            <p className="landing-detail">Define your goal. Break it into actionable steps. Keep your tasks, milestones, and decisions in one place.</p>
            <button className="primary-button" onClick={() => setStep("category")}>
              Start a project <span aria-hidden="true">↗</span>
            </button>
            <span className="landing-note">Start with an idea. No account required.</span>
            <div className="landing-workflow" aria-label="How Stella works">
              <div><span>01 / DEFINE</span><h2>Give your idea direction.</h2><p>Choose a focus and a goal that fits your timeline.</p></div>
              <div><span>02 / PLAN</span><h2>Make the next step clear.</h2><p>Get a roadmap with tasks and connected milestones.</p></div>
              <div><span>03 / BUILD</span><h2>Move forward with context.</h2><p>Track progress and work through questions with your AI assistant.</p></div>
            </div>
          </div>
        )}

        {step === "category" && (
          <ChoicePanel
            key="category"
            eyebrow="New project / 01"
            title="Choose your category"
            value={category}
            options={categories}
            placeholder="Type a category"
            submitLabel="Continue"
            onBack={() => setStep("landing")}
            onSubmit={submitCategory}
          />
        )}

        {step === "description" && (
          <ChoicePanel
            key="description"
            eyebrow={category}
            title="Choose a description"
            value={description}
            options={descriptions}
            placeholder="Type what you want to build"
            submitLabel="Continue"
            onBack={() => setStep("category")}
            onSubmit={submitDescription}
          />
        )}

        {step === "idea" && (
          <form className="form-panel idea-panel" onSubmit={submitIdea}>
            <div>
              <span className="eyebrow">{category} / {description}</span>
              <h1>Describe your idea.</h1>
            </div>
            <textarea
              aria-label="Your project idea"
              value={idea}
              onChange={(event) => setIdea(event.target.value)}
              placeholder="What do you want to build, who is it for, and what should it achieve?"
              rows={7}
            />
            {intakeMutation.isError && (
              <p className="error-text">{errorText(intakeMutation.error)}</p>
            )}
            <div className="panel-actions">
              <button type="button" className="secondary-button" onClick={() => setStep("description")}>
                Back
              </button>
              <button type="submit" className="primary-button" disabled={!idea.trim() || intakeMutation.isPending}>
                Submit idea
              </button>
            </div>
          </form>
        )}

        {step === "thinking" && <ThinkingPanel />}

        {step === "goalThinking" && (
          <ThinkingPanel
            eyebrow="Suggesting goals"
            title="Shaping the path..."
            message="Using your category, description, and enriched idea to suggest the next ambition level."
          />
        )}

        {step === "goalError" && (
          <div className="form-panel result-panel">
            <span className="eyebrow">Goal suggestions</span>
            <h1>We couldn’t generate your goals.</h1>
            <p>Your idea and answers are still here. Retry to pick up where you left off.</p>
            <p className="error-text" role="alert">{errorText(goalsMutation.error)}</p>
            <div className="panel-actions">
              <button type="button" className="secondary-button" onClick={goBackFromGoals}>
                Back
              </button>
              <button
                type="button"
                className="primary-button"
                disabled={goalsMutation.isPending || !goalsMutation.variables}
                onClick={() => {
                  if (goalsMutation.variables) goalsMutation.mutate(goalsMutation.variables)
                }}
              >
                Retry goals
              </button>
            </div>
          </div>
        )}

        {step === "projectThinking" && (
          <ThinkingPanel
            eyebrow="Creating project"
            title="Building your plan..."
            message="Organizing your goal into steps, milestones, and a realistic timeline."
          />
        )}

        {step === "clarify" && currentQuestion && (
          <form
            className="form-panel idea-panel question-panel"
            onSubmit={(event) => {
              event.preventDefault()
              goToNextQuestion()
            }}
          >
            <div className="question-copy">
              <span className="clarity-badge">Clarity {clarityPercent}%</span>
              <span className="eyebrow">{progressLabel}</span>
              <h2 className="question-title">{currentQuestion.question}</h2>
            </div>
            <textarea
              aria-label={currentQuestion.question}
              value={answers[questionIndex] ?? ""}
              onChange={(event) => updateAnswer(event.target.value)}
              placeholder="Add a quick answer, or skip this question."
              rows={6}
            />
            <div className="panel-actions three-actions">
              <button
                type="button"
                className="secondary-button"
                onClick={skipAssessment}
                disabled={goalsMutation.isPending || answersMutation.isPending}
              >
                Skip assessment
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={skipQuestion}
                disabled={goalsMutation.isPending || answersMutation.isPending}
              >
                Skip question
              </button>
              <button
                type="submit"
                className="primary-button"
                disabled={goalsMutation.isPending || answersMutation.isPending || !(answers[questionIndex]?.trim())}
              >
                Next
              </button>
            </div>
            {answersMutation.isError && (
              <p className="error-text" role="alert">{errorText(answersMutation.error)}</p>
            )}
          </form>
        )}

        {step === "goals" && (
          <div className="form-panel result-panel goals-panel">
            <span className="eyebrow">Goal suggestions</span>
            <h1>Choose where this idea should land.</h1>
            <div className="goals-meta">
              <span className="clarity-badge">Clarity {clarityPercent}%</span>
              {goalIdea && (
                <details className="idea-details">
                  <summary>View enriched idea</summary>
                  <p className="idea-details-body">{goalIdea}</p>
                </details>
              )}
            </div>
            <div className="goal-list">
              {goals.map((goal) => (
                <button
                  type="button"
                  className={`goal-option ${selectedGoal?.title === goal.title ? "selected" : ""}`}
                  key={goal.title}
                  aria-pressed={selectedGoal?.title === goal.title}
                  onClick={() => setSelectedGoal(goal)}
                >
                  <span>{goal.title}</span>
                  <small>{goal.description}</small>
                  <strong>{goal.complete_in} days</strong>
                </button>
              ))}
            </div>
            <div className="panel-actions">
              <button className="secondary-button" onClick={goBackFromGoals}>
                Back
              </button>
              <button
                className="primary-button"
                onClick={createProject}
                disabled={!selectedGoal || createProjectMutation.isPending}
              >
                Create project
              </button>
            </div>
            {createProjectMutation.isError && (
              <p className="error-text">{errorText(createProjectMutation.error)}</p>
            )}
          </div>
        )}

      </section>
    </main>
  )
}
