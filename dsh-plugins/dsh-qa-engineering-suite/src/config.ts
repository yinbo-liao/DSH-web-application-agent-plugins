/** Configuration surface for the QA engineering suite plugin. */

import Schema from '@deepseek-ai/schemastery'

export const PLUGIN_NAME = 'qa-engineering-suite'
export const PLUGIN_VERSION = '0.7.0'

export type ProfileName = 'quick' | 'full' | 'security' | 'e2e' | 'rag'
const PROFILES: readonly string[] = ['quick', 'full', 'security', 'e2e', 'rag']

export interface QaSuiteConfig {
  prompt?: boolean
  embeddedSkill?: boolean
  stackSnapshot?: boolean
  gatePlan?: boolean
  profileReview?: boolean
  taskReview?: boolean
  evidenceRead?: boolean
  reportRender?: boolean
  defaultProfile?: ProfileName
}

export type ResolvedQaSuiteConfig = Required<QaSuiteConfig>

export const Config = Schema.object({
  prompt: Schema.boolean().default(true).description('Contribute the QA workflow section to the system prompt.'),
  embeddedSkill: Schema.boolean().default(true).description('Register the embedded qa-engineering-suite skill with ctx.skills.'),
  stackSnapshot: Schema.boolean().default(true).description('Register qa_stack_snapshot.'),
  gatePlan: Schema.boolean().default(true).description('Register qa_gate_plan.'),
  profileReview: Schema.boolean().default(true).description('Register qa_profile_review.'),
  taskReview: Schema.boolean().default(true).description('Register qa_task_review.'),
  evidenceRead: Schema.boolean().default(true).description('Register qa_evidence_read.'),
  reportRender: Schema.boolean().default(true).description('Register qa_report_render.'),
  defaultProfile: Schema.string().default('quick').description('Default gate profile: quick | full | security | e2e | rag.'),
})

export function resolveConfig(config: QaSuiteConfig): ResolvedQaSuiteConfig {
  const defaultProfile = config.defaultProfile ?? 'quick'
  if (!PROFILES.includes(defaultProfile)) {
    throw new Error(`qa-engineering-suite: defaultProfile must be one of ${PROFILES.join(', ')} (got ${defaultProfile})`)
  }
  return {
    prompt: config.prompt ?? true,
    embeddedSkill: config.embeddedSkill ?? true,
    stackSnapshot: config.stackSnapshot ?? true,
    gatePlan: config.gatePlan ?? true,
    profileReview: config.profileReview ?? true,
    taskReview: config.taskReview ?? true,
    evidenceRead: config.evidenceRead ?? true,
    reportRender: config.reportRender ?? true,
    defaultProfile,
  }
}
