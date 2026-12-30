import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'

const profileRoot = process.env.DSH_PROFILE_NODE_MODULES ?? 'C:/Users/yinbo/.dsh/profiles/web'
function checkRealPackages() {
  try {
    const requireFromProfile = createRequire(pathToFileURL(`${profileRoot}/package.json`))
    for (const packageName of [
      '@deepseek-ai/cordis',
      '@deepseek-ai/dsh-system-prompt',
      '@deepseek-ai/dsh-tools',
      '@deepseek-ai/dsh-skill',
      '@deepseek-ai/schemastery',
    ]) {
      requireFromProfile.resolve(packageName)
    }
    return true
  } catch {
    return false
  }
}
const realPackagesAvailable = checkRealPackages()

test(
  'loads into real Cordis with system prompt, tool runtime and skill registry',
  { skip: !realPackagesAvailable && `DSH packages not found under ${profileRoot}` },
  async () => {
    const { Context } = await import('@deepseek-ai/cordis')
    const { default: SystemPrompt } = await import('@deepseek-ai/dsh-system-prompt')
    const { default: ToolRuntime } = await import('@deepseek-ai/dsh-tools')
    const { default: SkillRegistry } = await import('@deepseek-ai/dsh-skill')
    const plugin = await import('../lib/index.js')

    const ctx = new Context()
    await ctx.plugin(SystemPrompt)
    await ctx.plugin(ToolRuntime)
    await ctx.plugin(SkillRegistry)
    await ctx.plugin(plugin, { defaultProfile: 'quick' })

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
      assert.ok(section, 'prompt section registered')
      assert.match(section.text, /QA Engineering Suite v0\.7\.0/)

      const catalog = await ctx.skills.list({ cwd: process.cwd() })
      assert.ok(catalog.some(skill => skill.name === 'qa-engineering-suite'), 'embedded skill listed')
      const definition = await ctx.skills.get('qa-engineering-suite', { cwd: process.cwd() })
      assert.ok(definition, 'embedded skill loads')
      assert.match(definition.content, /QA Engineering Suite/)
      assert.equal(definition.invocation.modelInvocable, true)
      assert.equal(definition.invocation.userInvocable, true)

      const signal = new AbortController().signal
      const result = await ctx.tools.execute({
        callId: 'real-1',
        name: 'qa_stack_snapshot',
        arguments: { signals: 'backend/app\nfastapi\nreact' },
        signal,
      })
      assert.equal(result.isError, false)
      assert.equal(result.value.adapter, 'fastapi-react')
    } finally {
      await ctx.fiber.dispose()
    }
  },
)
