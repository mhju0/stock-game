import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import process from 'node:process'
import { buildProblems } from './src/buildGuard.js'

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  if (command === 'build') {
    // Vercel sets VERCEL_ENV=production only for the production deployment;
    // previews, CI and local builds keep the looser rule.
    const problems = buildProblems(env, { production: process.env.VERCEL_ENV === 'production' })
    if (problems.length) throw new Error(problems.join(' '))
  }
  return {
    plugins: [react()],
    test: {
      environment: 'jsdom',
      include: ['src/**/*.{test,spec}.{js,jsx}'],
    },
  }
})
