const PREFIX = "zero-to-one:expanded-step:"

export function readExpandedStep(projectId: string): string | null {
  try {
    return sessionStorage.getItem(PREFIX + projectId)
  } catch {
    return null
  }
}

export function rememberExpandedStep(projectId: string, stepId: string | null) {
  try {
    if (stepId === null) sessionStorage.removeItem(PREFIX + projectId)
    else sessionStorage.setItem(PREFIX + projectId, stepId)
  } catch {
    // The roadmap remains usable when the browser blocks storage.
  }
}

export function clearExpandedSteps() {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith(PREFIX)) sessionStorage.removeItem(key)
  }
}
