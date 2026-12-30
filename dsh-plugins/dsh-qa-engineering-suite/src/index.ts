/**
 * dsh-qa-engineering-suite — DSH Cordis plugin for the QA Engineering Suite.
 *
 * Registers:
 * - the embedded qa-engineering-suite skill with `ctx.skills` (optional service),
 * - a concise QA workflow section in the system prompt,
 * - six side-effect-free tools: stack snapshot, gate plan, profile review,
 *   task review, evidence reader and evidence markdown renderer.
 *
 * Command execution, file access, network and verification stay with the host
 * shell/CI and DSH approvals. The tools never read the filesystem, execute
 * processes or call the network.
 */

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import type { Context } from '@deepseek-ai/cordis'
import type { ToolDefinition } from '@deepseek-ai/dsh-tools'
import { PLUGIN_NAME, PLUGIN_VERSION, resolveConfig } from './config.js'
import type { QaSuiteConfig, ResolvedQaSuiteConfig } from './config.js'
import { buildPromptSection } from './prompt.js'
import {
  createEvidenceReadTool,
  createGatePlanTool,
  createProfileReviewTool,
  createReportRenderTool,
  createStackSnapshotTool,
  createTaskReviewTool,
} from './tools.js'

export const name = PLUGIN_NAME
export const inject = ['tools', 'systemPrompt'] as const

export { Config, PLUGIN_NAME, PLUGIN_VERSION, resolveConfig } from './config.js'
export type { QaSuiteConfig, ResolvedQaSuiteConfig } from './config.js'
export { buildPromptSection } from './prompt.js'
export * from './model.js'
export {
  createEvidenceReadTool,
  createGatePlanTool,
  createProfileReviewTool,
  createReportRenderTool,
  createStackSnapshotTool,
  createTaskReviewTool,
} from './tools.js'

interface EmbeddedSkill {
  name: string
  description: string
  whenToUse: string
  content: string
  path: string
  directory: string
}

interface SkillRegistryLike {
  register(skill: Record<string, unknown>): (() => void) | void
}

function readFrontmatterField(frontmatter: string, field: string): string {
  const match = frontmatter.match(new RegExp(`^${field}:\\s*["']?([^"'\\n]+)`, 'm'))
  return match?.[1]?.trim() ?? ''
}

function loadEmbeddedSkill(): EmbeddedSkill {
  const skillDir = fileURLToPath(new URL('../skill', import.meta.url))
  const skillMdPath = fileURLToPath(new URL('../skill/SKILL.md', import.meta.url))
  const raw = readFileSync(skillMdPath, 'utf8')
  const match = raw.match(/^---\s*\r?\n([\s\S]*?)\r?\n---\s*\r?\n([\s\S]*)$/)
  const frontmatter = match?.[1] ?? ''
  const body = (match?.[2] ?? raw).trimStart()
  return {
    name: 'qa-engineering-suite',
    description: readFrontmatterField(frontmatter, 'description') || 'QA engineering suite skill',
    whenToUse: readFrontmatterField(frontmatter, 'whenToUse') || 'Use for QA gates, test planning, security/reliability reviews and release evidence.',
    content: body,
    path: skillMdPath,
    directory: skillDir,
  }
}

function registerEmbeddedSkill(ctx: Context, config: ResolvedQaSuiteConfig): void {
  if (!config.embeddedSkill) return
  let skill: EmbeddedSkill
  try {
    skill = loadEmbeddedSkill()
  } catch (error) {
    ctx.logger.warn(
      `qa-engineering-suite: embedded skill unavailable: ${error instanceof Error ? error.message : String(error)}`,
    )
    return
  }
  const registerWith = (inner: unknown): void => {
    const holder = inner as { skills?: SkillRegistryLike } | undefined
    const skills = holder?.skills ?? (ctx as unknown as { skills?: SkillRegistryLike }).skills
    if (!skills || typeof skills.register !== 'function') return
    try {
      const disposer = skills.register({
        name: skill.name,
        description: skill.description,
        whenToUse: skill.whenToUse,
        content: skill.content,
        path: skill.path,
        source: 'bundled',
        provider: 'dsh-qa-engineering-suite',
        invocation: { modelInvocable: true, userInvocable: true },
        resourceBase: { kind: 'directory', path: skill.directory },
      })
      if (typeof disposer === 'function' && typeof ctx.addDisposer === 'function') {
        ctx.addDisposer(disposer)
      }
    } catch (error) {
      ctx.logger.warn(
        `qa-engineering-suite: could not register embedded skill: ${error instanceof Error ? error.message : String(error)}`,
      )
    }
  }
  const injectFn = (ctx as unknown as { inject?: (deps: string[], callback: (inner: unknown) => void) => unknown }).inject
  if (typeof injectFn === 'function') {
    injectFn.call(ctx, ['skills'], registerWith)
  } else if ((ctx as unknown as { skills?: SkillRegistryLike }).skills) {
    registerWith(ctx)
  } else {
    ctx.logger.info('qa-engineering-suite: skills service not available; embedded skill skipped')
  }
}

export function apply(ctx: Context, config: QaSuiteConfig = {}): void {
  const resolved = resolveConfig(config)
  const tools: ToolDefinition[] = []
  if (resolved.stackSnapshot) tools.push(createStackSnapshotTool())
  if (resolved.gatePlan) tools.push(createGatePlanTool(resolved.defaultProfile))
  if (resolved.profileReview) tools.push(createProfileReviewTool())
  if (resolved.taskReview) tools.push(createTaskReviewTool())
  if (resolved.evidenceRead) tools.push(createEvidenceReadTool())
  if (resolved.reportRender) tools.push(createReportRenderTool())
  for (const tool of tools) ctx.tools.register(tool)

  if (resolved.prompt) {
    ctx.systemPrompt.section({
      name: 'qa-engineering-suite:playbook',
      order: 950,
      text: buildPromptSection(resolved),
    })
  }
  registerEmbeddedSkill(ctx, resolved)

  ctx.logger.info(
    `qa-engineering-suite v${PLUGIN_VERSION} loaded: ${tools.length} tools, ` +
    `prompt=${resolved.prompt}, embeddedSkill=${resolved.embeddedSkill}`,
  )
}
