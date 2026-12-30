import assert from 'node:assert/strict'
import { test } from 'node:test'
import { Context } from '@deepseek-ai/cordis'
import SystemPrompt from '@deepseek-ai/dsh-system-prompt'
import ToolRuntime from '@deepseek-ai/dsh-tools'
import * as plugin from '../lib/index.js'

const signal = new AbortController().signal
let callCounter = 0

async function setup(config = {}, options = {}) {
  const ctx = new Context()
  await ctx.plugin(SystemPrompt)
  await ctx.plugin(ToolRuntime)
  const registrations = []
  const disposers = []
  if (options.provideSkills !== false) {
    ctx.provide('skills', {
      register(skill) {
        registrations.push(skill)
        return () => {
          disposers.push(skill.name)
        }
      },
    })
  }
  await ctx.plugin(plugin, config)
  return { ctx, registrations, disposers }
}

function textOf(result) {
  return result.content.map(block => (block.type === 'text' ? block.text : '')).join('\n')
}

async function run(ctx, name, args = {}) {
  callCounter += 1
  return ctx.tools.execute({ callId: `call-${callCounter}`, name, arguments: args, signal })
}

function sampleEvidence(overrides = {}) {
  return JSON.stringify({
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
  })
}

test('registers five tools, prompt section and embedded skill', async () => {
  const { ctx, registrations } = await setup()
  try {
    const names = ctx.tools.schemas().map(schema => schema.name).sort()
    assert.deepEqual(names, [
      'qa_evidence_read',
      'qa_gate_plan',
      'qa_profile_review',
      'qa_report_render',
      'qa_stack_snapshot',
      'qa_task_review',
    ])
    const assembly = await ctx.systemPrompt.assemble()
    const section = assembly.sections.find(entry => entry.name === 'qa-engineering-suite:playbook')
    assert.ok(section)
    assert.match(section.text, /dry-run by default/i)
    assert.match(section.text, /qa_evidence_read/)
    assert.match(section.text, /never weave|Never weaken gates/i)

    assert.equal(registrations.length, 1)
    const skill = registrations[0]
    assert.equal(skill.name, 'qa-engineering-suite')
    assert.match(skill.description, /Quality-gate/i)
    assert.match(skill.content, /QA Engineering Suite/)
    assert.ok(!skill.content.startsWith('---'))
    assert.equal(skill.invocation.modelInvocable, true)
    assert.equal(skill.invocation.userInvocable, true)
    assert.equal(skill.resourceBase.kind, 'directory')
    assert.match(skill.resourceBase.path, /skill$/)
  } finally {
    await ctx.fiber.dispose()
  }
})

test('loads without skills service and registers skill if service appears later', async () => {
  const { ctx, registrations } = await setup({}, { provideSkills: false })
  try {
    assert.equal(ctx.tools.schemas().length, 6)
    assert.equal(registrations.length, 0)
    assert.equal(typeof ctx.skills, 'undefined')
    ctx.provide('skills', {
      register(skill) {
        registrations.push(skill)
        return () => {}
      },
    })
    assert.equal(registrations.length, 1)
    assert.equal(registrations[0].name, 'qa-engineering-suite')
  } finally {
    await ctx.fiber.dispose()
  }
})

test('config disables tools, prompt and embedded skill', async () => {
  const { ctx, registrations } = await setup({
    prompt: false,
    embeddedSkill: false,
    stackSnapshot: false,
    gatePlan: false,
    profileReview: false,
    reportRender: false,
  })
  try {
    const names = ctx.tools.schemas().map(schema => schema.name).sort()
    assert.deepEqual(names, ['qa_evidence_read', 'qa_task_review'])
    const assembly = await ctx.systemPrompt.assemble()
    assert.ok(!assembly.sections.some(entry => entry.name === 'qa-engineering-suite:playbook'))
    assert.equal(registrations.length, 0)
  } finally {
    await ctx.fiber.dispose()
  }
})

test('invalid config is rejected', async () => {
  await assert.rejects(async () => {
    const ctx = new Context()
    await ctx.plugin(SystemPrompt)
    await ctx.plugin(ToolRuntime)
    await ctx.plugin(plugin, { defaultProfile: 'bogus' })
  }, /defaultProfile/)
})

test('stack snapshot and gate plan tools run through the tool runtime', async () => {
  const { ctx } = await setup()
  try {
    const snapshot = await run(ctx, 'qa_stack_snapshot', { signals: 'fastapi\nreact\nplaywright.config.ts' })
    assert.equal(snapshot.isError, false)
    assert.equal(snapshot.value.adapter, 'fastapi-react')
    assert.match(textOf(snapshot), /fastapi-react/)

    const plan = await run(ctx, 'qa_gate_plan', { profile: 'quick', adapter: 'fastapi-react' })
    assert.equal(plan.isError, false)
    assert.equal(plan.value.valid, true)
    assert.match(textOf(plan), /backend-pytest/)
    assert.match(textOf(plan), /Functional/)

    const security = await run(ctx, 'qa_gate_plan', {
      profile: 'security', adapter: 'fastapi-react', include_network: false,
    })
    const pip = security.value.checks.find(item => item.id === 'pip-audit')
    assert.equal(pip.status, 'skipped')
    assert.match(pip.skipReason, /include-network/)

    const hostPlan = await run(ctx, 'qa_gate_plan', {
      profile: 'full',
      adapter: 'fastapi-react',
      node_major: 24,
      available_paths: 'frontend/node_modules\nbackend/alembic.ini\nbackend/app',
      available_commands: 'docker',
    })
    const unit = hostPlan.value.checks.find(item => item.id === 'frontend-unit')
    assert.equal(unit.status, 'skipped')
    assert.match(unit.skipReason, /Node 24 detected/)
  } finally {
    await ctx.fiber.dispose()
  }
})

test('profile review and evidence tools enforce required dimensions', async () => {
  const { ctx } = await setup()
  try {
    const review = await run(ctx, 'qa_profile_review', {
      profile_json: JSON.stringify(plugin.defaultProfileForAdapter('fastapi-react')),
    })
    assert.equal(review.isError, false)
    assert.equal(review.value.valid, true)
    assert.ok(review.value.counts.checks > 0)

    const invalid = await run(ctx, 'qa_profile_review', {
      profile_json: JSON.stringify({ version: 2, adapter: 'x', checks: {}, profiles: {} }),
    })
    assert.equal(invalid.isError, false)
    assert.equal(invalid.value.valid, false)
    assert.match(textOf(invalid), /INVALID/)

    const pass = await run(ctx, 'qa_evidence_read', { evidence: sampleEvidence() })
    assert.equal(pass.isError, false)
    assert.equal(pass.value.verdict, 'PASS')
    assert.match(textOf(pass), /\*\*PASS\*\*/)

    const conditional = await run(ctx, 'qa_evidence_read', {
      evidence: sampleEvidence({ requiredDimensions: ['Functional', 'Security', 'UX', 'Performance'] }),
    })
    assert.equal(conditional.value.verdict, 'CONDITIONAL')
    assert.deepEqual(conditional.value.requiredDimensionsNotPassed, ['Performance'])

    const fail = await run(ctx, 'qa_evidence_read', {
      evidence: sampleEvidence({
        checks: [
          { id: 'backend-pytest', status: 'failed', required: true, dimension: 'Functional', exitCode: 1 },
        ],
      }),
    })
    assert.equal(fail.value.verdict, 'FAIL')

    const rendered = await run(ctx, 'qa_report_render', { evidence: sampleEvidence() })
    assert.equal(rendered.isError, false)
    assert.match(rendered.value.markdown, /# QA evidence summary/)
    assert.match(textOf(rendered), /PASS/)

    const taskReview = await run(ctx, 'qa_task_review', {
      task_id: 'T-900',
      title: 'Sample task',
      acceptance: '- made.txt exists',
      required_checks: 'npm run build',
      write_scope: 'frontend/',
      changed_files: 'frontend/build/main.js\noutside.txt',
      evidence: JSON.stringify({
        schemaVersion: 'qa-task-evidence-v1',
        suite: 'qa-engineering-suite',
        version: '0.7.0',
        taskId: 'T-900',
        verdict: 'PASS',
        checks: [{ id: 'task-check-1', title: 'npm run build', status: 'passed', required: true }],
      }),
    })
    assert.equal(taskReview.isError, false)
    assert.equal(taskReview.value.verdict, 'FAIL')
    assert.deepEqual(taskReview.value.scopeViolations, ['outside.txt'])
    assert.match(textOf(taskReview), /Task review/)
  } finally {
    await ctx.fiber.dispose()
  }
})

test('tool parse errors are returned as error results', async () => {
  const { ctx } = await setup()
  try {
    const result = await run(ctx, 'qa_evidence_read', { evidence: '{not json' })
    assert.equal(result.isError, true)
    assert.match(textOf(result), /JSON parse error/)
  } finally {
    await ctx.fiber.dispose()
  }
})
