import { defineConfig } from '@playwright/test'
import board from './playwright.config'

// Reuse the app build, test sign-in and browser settings. Isolate each measurement.
export default defineConfig(board, {
  testDir: 'perf',
  testMatch: '*.perf.ts',
  workers: 1,
  fullyParallel: false,
  timeout: 600_000,
})
