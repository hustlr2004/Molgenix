import { useCallback, useEffect, useRef, useState } from 'react'
import { pollPipelineStatus, runPipeline } from '../services/api'

const STEP_NAMES = [
  'Target Analysis',
  'Molecule Generation',
  'ADMET Screening',
  'Molecular Docking',
  'Report Generation',
]

const STEP_DETAILS = {
  'Target Analysis': 'Parsing target context...',
  'Molecule Generation': 'Generating candidates...',
  'ADMET Screening': 'Scoring...',
  'Molecular Docking': 'Docking...',
  'Report Generation': 'Assembling report...',
}

function makeSteps() {
  return STEP_NAMES.map((name, index) => ({
    name,
    status: index === 0 ? 'running' : 'pending',
    detail: index === 0 ? STEP_DETAILS[name] : null,
    duration: null,
  }))
}

function readCachedPipeline(targetId) {
  if (!targetId) {
    return null
  }

  try {
    const cached = window.localStorage.getItem('mgx_last_pipeline')
    if (!cached) {
      return null
    }

    const parsed = JSON.parse(cached)
    return parsed?.target?.id === targetId ? parsed : null
  } catch {
    return null
  }
}

function createCompletedSteps(target, result, runStartedAt) {
  const now = Date.now()
  const totalSeconds = Math.max(1, (now - runStartedAt) / 1000)
  const weights = [0.14, 0.26, 0.18, 0.28, 0.14]
  const durations = weights.map((weight) => Number((totalSeconds * weight).toFixed(1)))
  const bestDocking = result?.docking_results?.length
    ? Math.min(...result.docking_results.map((entry) => entry.docking_score))
    : null

  return [
    {
      name: 'Target Analysis',
      status: 'complete',
      detail: `${target?.name || result?.target?.name || 'Target'} identified`,
      duration: durations[0],
    },
    {
      name: 'Molecule Generation',
      status: 'complete',
      detail: `${result?.molecules?.length || 0} molecules`,
      duration: durations[1],
    },
    {
      name: 'ADMET Screening',
      status: 'complete',
      detail: `${result?.admet_results?.length || 0} compounds scored`,
      duration: durations[2],
    },
    {
      name: 'Molecular Docking',
      status: 'complete',
      detail: bestDocking !== null ? `Best score ${bestDocking} kcal/mol` : 'Docking complete',
      duration: durations[3],
    },
    {
      name: 'Report Generation',
      status: 'complete',
      detail: result?.report_url ? 'PDF generated' : 'Report complete',
      duration: durations[4],
    },
  ]
}

export function usePipeline(targetId) {
  const initialResult = readCachedPipeline(targetId)
  const [steps, setSteps] = useState(() =>
    initialResult ? createCompletedSteps(initialResult.target, initialResult, Date.now() - 7000) : makeSteps(),
  )
  const [isRunning, setIsRunning] = useState(false)
  const [isComplete, setIsComplete] = useState(Boolean(initialResult))
  const [error, setError] = useState('')
  const [result, setResult] = useState(initialResult)
  const progressIntervalRef = useRef(null)
  const progressStartedAtRef = useRef(0)
  const activeStepRef = useRef(0)
  const pollCleanupRef = useRef(null)

  const stopProgressSimulation = useCallback(() => {
    if (progressIntervalRef.current) {
      window.clearInterval(progressIntervalRef.current)
      progressIntervalRef.current = null
    }
  }, [])

  const stopPolling = useCallback(() => {
    if (pollCleanupRef.current) {
      pollCleanupRef.current()
      pollCleanupRef.current = null
    }
  }, [])

  useEffect(() => {
    return () => {
      stopProgressSimulation()
      stopPolling()
    }
  }, [stopPolling, stopProgressSimulation])

  const updateSteps = useCallback((target, pipelineResult = result) => {
    if (!pipelineResult) {
      return
    }

    setSteps(createCompletedSteps(target, pipelineResult, progressStartedAtRef.current || Date.now()))
  }, [result])

  const simulateProgress = useCallback(() => {
    activeStepRef.current = 0
    progressStartedAtRef.current = Date.now()
    setSteps(makeSteps())

    progressIntervalRef.current = window.setInterval(() => {
      setSteps((current) => {
        if (activeStepRef.current >= STEP_NAMES.length - 1) {
          return current
        }

        const now = Date.now()
        const nextSteps = current.map((step, index) => {
          if (index < activeStepRef.current) {
            return step
          }

          if (index === activeStepRef.current) {
            return {
              ...step,
              status: 'complete',
              detail: step.detail || STEP_DETAILS[step.name],
              duration: Number(((now - progressStartedAtRef.current) / 1000).toFixed(1)),
            }
          }

          if (index === activeStepRef.current + 1) {
            return {
              ...step,
              status: 'running',
              detail: STEP_DETAILS[step.name],
            }
          }

          return step
        })

        activeStepRef.current += 1
        return nextSteps
      })
    }, 1600)
  }, [])

  const run = useCallback(async (query, seedSmiles, nMolecules) => {
    setError('')
    setIsComplete(false)
    setIsRunning(true)
    stopPolling()
    stopProgressSimulation()
    simulateProgress()

    try {
      const pipelineResult = await runPipeline(query, seedSmiles, nMolecules)
      window.localStorage.setItem('mgx_last_pipeline', JSON.stringify(pipelineResult))
      setResult(pipelineResult)
      stopProgressSimulation()
      updateSteps(pipelineResult.target, pipelineResult)

      pollCleanupRef.current = pollPipelineStatus(
        pipelineResult.target?.id || targetId,
        (target) => updateSteps(target, pipelineResult),
      )

      setIsComplete(true)
      setIsRunning(false)
      stopPolling()
      return pipelineResult
    } catch (requestError) {
      stopProgressSimulation()
      setIsRunning(false)
      setIsComplete(false)
      setError(requestError.message)
      setSteps(makeSteps())
      throw requestError
    }
  }, [simulateProgress, stopPolling, stopProgressSimulation, targetId, updateSteps])

  return {
    run,
    steps,
    isRunning,
    isComplete,
    error,
    result,
    updateSteps,
  }
}
