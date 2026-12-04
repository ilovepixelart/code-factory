export interface TaskAttempt {
  task_id: string
  run_no: number
  role: 'build' | 'escape' | 'clean'
  passed: boolean | null
  blocking: number | null
}

function outcome(task: TaskAttempt) {
  if (task.role !== 'clean') return task.passed
  return task.blocking == null ? null : task.blocking === 0
}

function index(tasks: TaskAttempt[]) {
  return new Map(
    tasks.map((task) => [JSON.stringify([task.task_id, task.run_no, task.role]), task]),
  )
}

function change(before?: TaskAttempt, after?: TaskAttempt) {
  if (!before) return 'Only in candidate'
  if (!after) return 'Only in baseline'
  const old = outcome(before)
  const current = outcome(after)
  if (old === null || current === null) return 'Unknown'
  if (old === current) return current ? 'Still passing' : 'Still failing'
  return current ? 'Newly passing' : 'Newly failing'
}

export function compareTasks(baseline: TaskAttempt[], candidate: TaskAttempt[]) {
  const before = index(baseline)
  const after = index(candidate)
  return [...new Map([...before, ...after])].map(([key, task]) => {
    const previous = before.get(key)
    const current = after.get(key)
    return { key, task, change: change(previous, current) }
  })
}
