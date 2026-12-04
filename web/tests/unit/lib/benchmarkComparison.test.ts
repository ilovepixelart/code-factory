import { describe, expect, it } from 'vitest'
import { compareTasks, type TaskAttempt } from '../../../src/lib/benchmarkComparison'

const build = (task_id: string, run_no: number, passed: boolean): TaskAttempt => ({
  task_id,
  run_no,
  role: 'build',
  passed,
  blocking: null,
})

describe('benchmark task evidence', () => {
  it('matches attempts independently of order and keeps unmatched evidence separate', () => {
    const before = [
      build('a', 1, false),
      build('a', 2, true),
      build('b', 1, true),
      build('c', 1, false),
    ]
    const after = [
      build('a', 2, false),
      build('d', 1, false),
      build('a', 1, true),
      build('b', 1, true),
    ]
    expect(compareTasks(before, after).map((row) => row.change)).toEqual([
      'Newly passing',
      'Newly failing',
      'Still passing',
      'Only in baseline',
      'Only in candidate',
    ])
  })

  it('treats clean attempts with missing evidence as unknown', () => {
    const clean: TaskAttempt = {
      task_id: 'clean',
      run_no: 1,
      role: 'clean',
      blocking: 1,
      passed: null,
    }
    const result = (blocking: number | null) =>
      compareTasks([clean], [{ ...clean, blocking }])[0]?.change
    expect(result(0)).toBe('Newly passing')
    expect(result(2)).toBe('Still failing')
    expect(result(null)).toBe('Unknown')
  })
})
