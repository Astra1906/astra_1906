import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import ts from 'typescript'

const source = await readFile(new URL('../src/backendWarmup.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const moduleObject = { exports: {} }
new Function('exports', 'module', compiled)(moduleObject.exports, moduleObject)
const { BackendHealthUnavailable, BackendWarmupTimedOut, SingleFlightGate, waitForBackendReady } = moduleObject.exports

test('a 502 during cold start retries and continues after health recovers', async () => {
  let attempts = 0
  let now = 0
  const phases = []
  await waitForBackendReady({
    check: async () => {
      attempts += 1
      if (attempts === 1) throw { status: 502, message: 'Bad Gateway' }
    },
    now: () => now,
    sleep: async (milliseconds) => { now += milliseconds },
    onTemporaryFailure: (phase) => phases.push(phase),
  })
  assert.equal(attempts, 2)
  assert.deepEqual(phases, ['waking'])
  assert.equal(now, 1_000)
})

test('a health timeout is retried and a later healthy response succeeds', async () => {
  let attempts = 0
  let now = 0
  const phases = []
  await waitForBackendReady({
    check: async () => {
      attempts += 1
      if (attempts === 1) throw { status: 0, message: 'Health check timed out.' }
    },
    now: () => now,
    sleep: async (milliseconds) => { now += milliseconds },
    onTemporaryFailure: (phase) => phases.push(phase),
  })
  assert.equal(attempts, 2)
  assert.deepEqual(phases, ['connecting'])
})

test('health retries stop at the configured 120-second deadline', async () => {
  let now = 0
  const delays = []
  await assert.rejects(waitForBackendReady({
    check: async () => { throw { status: 0, message: 'Health check timed out.' } },
    now: () => now,
    sleep: async (milliseconds) => { delays.push(milliseconds); now += milliseconds },
  }), BackendWarmupTimedOut)
  assert.equal(now, 120_000)
  assert.deepEqual(delays.slice(0, 6), [1_000, 2_000, 4_000, 8_000, 10_000, 10_000])
  assert.ok(delays.every((delay) => delay <= 10_000))
})

test('a non-startup HTTP response is reported immediately as a configuration/connectivity issue', async () => {
  let attempts = 0
  await assert.rejects(waitForBackendReady({
    check: async () => { attempts += 1; throw { status: 404, message: 'Not found' } },
    sleep: async () => assert.fail('permanent health errors must not be retried'),
  }), BackendHealthUnavailable)
  assert.equal(attempts, 1)
})

test('single-flight gate suppresses duplicate non-idempotent submissions', async () => {
  const gate = new SingleFlightGate()
  let postCount = 0
  let releaseFirst
  const blocked = new Promise((resolve) => { releaseFirst = resolve })
  async function submitOnce() {
    if (!gate.tryAcquire()) return
    try { postCount += 1; await blocked } finally { gate.release() }
  }
  const first = submitOnce()
  await submitOnce()
  assert.equal(postCount, 1)
  releaseFirst()
  await first
})
