import assert from 'node:assert/strict'
import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { test } from 'node:test'
import {
  DIMENSIONS,
  analyzeEvidence,
  defaultProfileForAdapter,
  planGate,
  renderEvidenceMarkdown,
  reviewTask,
  stackSnapshot,
  validateProfileObject,
} from '../lib/model.js'

test('stack snapshot recommends adapters from supplied signals only', () => {
  const fastapi = stackSnapshot('backend/app\nbackend/tests\nfastapi\nfrontend/package.json\nreact\nplaywright.config.ts')
  assert.equal(fastapi.adapter, 'fastapi-react')
  assert.ok(fastapi.observed.some(item => item.includes('backend application')))
  assert.deepEqual(fastapi.missing, [])

  const django = stackSnapshot('manage.py\ndjango\nrequirements.txt')
  assert.equal(django.adapter, 'django')

  const next = stackSnapshot('package.json\nnext\nreact')
  assert.equal(next.adapter, 'next')

  const empty = stackSnapshot('README.md')
  assert.equal(empty.adapter, 'generic')
  assert.ok(empty.missing.length > 0)
})

test('built-in catalog plans profile checks and flag gating', () => {
  const quick = planGate({ profileName: 'quick', adapter: 'fastapi-react' })
  assert.equal(quick.valid, true)
  assert.ok(quick.requiredDimensions.includes('Functional'))
  assert.ok(quick.requiredDimensions.includes('Security'))
  assert.ok(quick.requiredDimensions.includes('UX'))
  assert.ok(quick.checks.some(item => item.id === 'backend-pytest' && item.status === 'planned'))
  assert.ok(quick.checks.some(item => item.id === 'frontend-typecheck'))

  const security = planGate({ profileName: 'security', adapter: 'fastapi-react', includeNetwork: false })
  assert.ok(security.checks.some(item => item.id === 'pip-audit' && item.status === 'skipped'))
  const withNetwork = planGate({ profileName: 'security', adapter: 'fastapi-react', includeNetwork: true })
  assert.ok(withNetwork.checks.some(item => item.id === 'pip-audit' && item.status === 'planned'))

  const e2e = planGate({ profileName: 'e2e', adapter: 'fastapi-react', includeE2e: true })
  assert.ok(e2e.checks.some(item => item.id === 'frontend-e2e-login' && item.status === 'planned'))
})

test('profile JSON is validated and used when supplied', () => {
  const profile = defaultProfileForAdapter('fastapi-react')
  const valid = validateProfileObject(profile)
  assert.equal(valid.valid, true, valid.errors.join('; '))
  assert.equal(valid.profile.checks['backend-pytest'].dimension, 'Functional')

  const invalid = validateProfileObject({ version: 2, adapter: 'nope', checks: {}, profiles: {} })
  assert.equal(invalid.valid, false)
  assert.ok(invalid.errors.some(error => error.includes('version')))
  assert.ok(invalid.errors.some(error => error.includes('checks')))
  assert.ok(invalid.errors.some(error => error.includes('profiles')))

  const planned = planGate({
    profileName: 'quick',
    profileJson: JSON.stringify(profile),
  })
  assert.equal(planned.source, 'profile-json')
  assert.equal(planned.valid, true)
  assert.ok(planned.checks.length > 0)

  const missing = planGate({ profileName: 'e2e', profileJson: JSON.stringify({ ...profile, profiles: { quick: profile.profiles.quick } }) })
  assert.equal(missing.valid, false)
  assert.ok(missing.errors.some(error => error.includes('required entry')))
})

test('repo profile validates when available', () => {
  const profilePath = new URL('../../../.qa-suite.yml', import.meta.url)
  if (!existsSync(profilePath)) return
  const validation = validateProfileObject(JSON.parse(readFileSync(profilePath, 'utf8')))
  assert.equal(validation.valid, true, validation.errors.join('; '))
  assert.equal(validation.profile.adapter, 'fastapi-react')
  const planned = planGate({ profileName: 'full', profileJson: readFileSync(profilePath, 'utf8') })
  assert.equal(planned.valid, true)
  assert.ok(planned.checks.some(item => item.id === 'backend-coverage'))
})

test('bundled profile templates validate', () => {
  const templatesDir = new URL('../templates/', import.meta.url)
  if (!existsSync(templatesDir)) return
  const files = readdirSync(templatesDir).filter(name => name.endsWith('.yml'))
  assert.ok(files.length >= 2)
  for (const file of files) {
    const validation = validateProfileObject(JSON.parse(readFileSync(new URL(`../templates/${file}`, import.meta.url), 'utf8')))
    assert.equal(validation.valid, true, `${file}: ${validation.errors.join('; ')}`)
  }
})

function makeEvidence(overrides = {}) {
  return {
    schemaVersion: 'qa-evidence-v1',
    suite: 'qa-engineering-suite',
    version: '0.6.0',
    profile: 'quick',
    overall: 'pass',
    dryRun: false,
    requiredDimensions: ['Functional', 'Security', 'UX'],
    checks: [
      { id: 'backend-pytest', status: 'passed', required: true, dimension: 'Functional', exitCode: 0 },
      { id: 'secret-scan', status: 'passed', required: true, dimension: 'Security', exitCode: 0 },
      { id: 'frontend-typecheck', status: 'passed', required: true, dimension: 'UX', exitCode: 0 },
    ],
    ...overrides,
  }
}

test('evidence reader computes dimension statuses and required-dimension verdicts', () => {
  const pass = analyzeEvidence(makeEvidence())
  assert.equal(pass.verdict, 'PASS')
  assert.equal(pass.valid, true)
  assert.equal(pass.requiredDimensionsNotPassed.length, 0)
  assert.equal(pass.dimensions.Functional.status, 'pass')
  assert.equal(pass.dimensions.Performance.status, 'not_run')
  assert.equal(pass.selfReported, true)

  const missingRequired = analyzeEvidence(makeEvidence({
    requiredDimensions: ['Functional', 'Security', 'UX', 'Performance'],
  }))
  assert.equal(missingRequired.verdict, 'CONDITIONAL')
  assert.deepEqual(missingRequired.requiredDimensionsNotPassed, ['Performance'])

  const failing = analyzeEvidence(makeEvidence({
    checks: [
      { id: 'backend-pytest', status: 'failed', required: true, dimension: 'Functional', exitCode: 1 },
      { id: 'secret-scan', status: 'passed', required: true, dimension: 'Security', exitCode: 0 },
      { id: 'frontend-typecheck', status: 'passed', required: true, dimension: 'UX', exitCode: 0 },
    ],
  }))
  assert.equal(failing.verdict, 'FAIL')
  assert.deepEqual(failing.failures, ['backend-pytest'])

  const skippedRequired = analyzeEvidence(makeEvidence({
    checks: [
      { id: 'backend-pytest', status: 'skipped', required: true, dimension: 'Functional' },
      { id: 'secret-scan', status: 'passed', required: true, dimension: 'Security', exitCode: 0 },
      { id: 'frontend-typecheck', status: 'passed', required: true, dimension: 'UX', exitCode: 0 },
    ],
  }))
  assert.equal(skippedRequired.dimensions.Functional.status, 'blocked')
  assert.equal(skippedRequired.verdict, 'CONDITIONAL')
  assert.ok(skippedRequired.skippedRequired.includes('backend-pytest'))

  const dryRun = analyzeEvidence(makeEvidence({ dryRun: true, overall: 'planned' }))
  assert.equal(dryRun.verdict, 'CONDITIONAL')

  const override = analyzeEvidence(makeEvidence(), ['Functional', 'Performance'])
  assert.equal(override.verdict, 'CONDITIONAL')
  assert.deepEqual(override.requiredDimensionsNotPassed, ['Performance'])

  const invalid = analyzeEvidence({ schemaVersion: 'v0', checks: 'nope' })
  assert.equal(invalid.valid, false)
  assert.ok(invalid.schemaErrors.length >= 2)
  assert.equal(invalid.verdict, 'CONDITIONAL')
})

test('evidence markdown lists dimensions, required failures and verification note', () => {
  const summary = analyzeEvidence(makeEvidence({ requiredDimensions: ['Functional', 'Performance'] }))
  const markdown = renderEvidenceMarkdown(summary)
  assert.match(markdown, /CONDITIONAL/)
  assert.match(markdown, /Performance/)
  assert.match(markdown, /self-reported/i)
  assert.match(markdown, /required dimensions not passed: Performance/i)
})

test('dimension list stays stable', () => {
  assert.deepEqual([...DIMENSIONS], ['Functional', 'Security', 'Reliability', 'UX', 'RAG Memory', 'Performance'])
})

test('gate planner evaluates host facts when supplied', () => {
  const profile = defaultProfileForAdapter('fastapi-react')
  const withoutFacts = planGate({ profileName: 'full', profileJson: JSON.stringify(profile) })
  const unitWithoutFacts = withoutFacts.checks.find(item => item.id === 'frontend-unit')
  assert.equal(unitWithoutFacts.status, 'planned')
  assert.equal(unitWithoutFacts.conditionUnchecked, true)

  const withNode24 = planGate({
    profileName: 'full',
    profileJson: JSON.stringify(profile),
    hostFacts: {
      nodeMajor: 24,
      paths: ['backend/venv/Scripts/python.exe', 'frontend/node_modules', 'frontend/scripts/check_bundle.js', 'backend/alembic.ini', 'backend/scripts/ai_eval.py', 'backend/app', 'docker-compose.yml', 'compose.yml'],
      commands: ['docker', 'npm', 'npx', 'node'],
    },
  })
  const unit = withNode24.checks.find(item => item.id === 'frontend-unit')
  assert.equal(unit.status, 'skipped')
  assert.match(unit.skipReason, /Node 24 detected/)
  assert.equal(unit.conditionUnchecked, undefined)
  assert.equal(withNode24.checks.find(item => item.id === 'pytest' || item.id === 'backend-pytest').status, 'planned')

  const missingDeps = planGate({
    profileName: 'quick',
    profileJson: JSON.stringify(profile),
    hostFacts: { paths: [], commands: [] },
  })
  const typecheck = missingDeps.checks.find(item => item.id === 'frontend-typecheck')
  assert.equal(typecheck.status, 'skipped')
  assert.match(typecheck.skipReason, /missing path/)
})

function taskEvidence(taskId = 'T-900') {
  return {
    schemaVersion: 'qa-task-evidence-v1',
    suite: 'qa-engineering-suite',
    version: '0.7.0',
    taskId,
    verdict: 'PASS',
    overall: 'pass',
    writeScope: ['made.txt'],
    scopeViolations: [],
    checks: [
      { id: 'task-check-1', title: 'npm run build', status: 'passed', required: true, exitCode: 0 },
      { id: 'task-check-2', title: 'python -m pytest tests -q', status: 'passed', required: true, exitCode: 0 },
    ],
  }
}

test('task review computes scope violations, coverage and verdict', () => {
  const pass = reviewTask({
    taskId: 'T-900',
    title: 'Sample task',
    acceptance: '- made.txt exists\n- build passes',
    requiredChecks: 'cd frontend; npm run build\ncd backend; python -m pytest tests -q',
    writeScope: '- made.txt\n- frontend/',
    changedFiles: 'made.txt\nfrontend/build/main.js\n.teamrelay/tasks/T-900.md\n.qa-evidence/run/report.json',
    evidence: taskEvidence(),
  })
  assert.equal(pass.verdict, 'PASS')
  assert.deepEqual(pass.changedFiles, ['made.txt', 'frontend/build/main.js'])
  assert.deepEqual(pass.scopeViolations, [])
  assert.equal(pass.requiredCheckCoverage.length, 2)
  assert.ok(pass.requiredCheckCoverage.every(item => item.matched && item.status === 'passed'))
  assert.equal(pass.acceptanceReviewRequired, true)
  assert.equal(pass.selfReported, true)

  const violation = reviewTask({
    taskId: 'T-900',
    requiredChecks: 'npm run build',
    writeScope: 'frontend/',
    changedFiles: 'outside.txt\nfrontend/src/a.tsx',
    evidence: taskEvidence(),
  })
  assert.equal(violation.verdict, 'FAIL')
  assert.deepEqual(violation.scopeViolations, ['outside.txt'])

  const missingEvidence = reviewTask({
    taskId: 'T-900',
    requiredChecks: 'npm run build',
    writeScope: 'frontend/',
    changedFiles: 'frontend/src/a.tsx',
  })
  assert.equal(missingEvidence.verdict, 'CONDITIONAL')
  assert.equal(missingEvidence.requiredCheckCoverage[0].matched, false)

  const unmatched = reviewTask({
    taskId: 'T-900',
    requiredChecks: 'npm run build\nnpm run e2e',
    writeScope: 'frontend/',
    changedFiles: 'frontend/src/a.tsx',
    evidence: taskEvidence(),
  })
  assert.equal(unmatched.verdict, 'CONDITIONAL')
  assert.equal(unmatched.requiredCheckCoverage[1].status, 'not_found')

  const gateEvidence = reviewTask({
    taskId: 'T-900',
    requiredChecks: 'backend-pytest',
    writeScope: '.',
    changedFiles: '',
    evidence: makeEvidence(),
  })
  assert.equal(gateEvidence.verdict, 'PASS')
  assert.equal(gateEvidence.evidenceVerdict, 'PASS')
})
