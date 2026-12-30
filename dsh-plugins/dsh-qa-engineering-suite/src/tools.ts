/**
 * Five deterministic, side-effect-free tools. They never read files, execute
 * processes or call the network; host tools/scripts do that behind approvals.
 */

import { defineTool } from '@deepseek-ai/dsh-tools'
import type { ToolDefinition } from '@deepseek-ai/dsh-tools'
import { ADAPTERS, DIMENSIONS, PROFILES, analyzeEvidence, planGate, renderEvidenceMarkdown, stackSnapshot, validateProfileObject } from './model.js'
import type { EvidenceSummary, GatePlanResult, ProfileName, StackSnapshotResult } from './model.js'

const JSON_OUTPUT = {
  type: 'json' as const,
  description: 'Structured QA planning/evidence value; render as Markdown.',
}

function text(value: string): Array<{ type: 'text'; text: string }> {
  return [{ type: 'text', text: value }]
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function parseJson<T = unknown>(raw: string, label: string): T {
  try {
    return JSON.parse(raw) as T
  } catch (error) {
    throw new Error(`${label} JSON parse error: ${error instanceof Error ? error.message : String(error)}`)
  }
}

function parseDimensions(value: unknown): string[] | undefined {
  if (typeof value !== 'string' || value.trim() === '') return undefined
  return value.split(',').map(item => item.trim()).filter(item => item.length > 0)
}

function renderPlanMarkdown(plan: GatePlanResult): string {
  const lines = [
    `# QA gate plan — profile **${plan.profile}** (${plan.adapter})`,
    '',
    `Source: ${plan.source} · valid: ${plan.valid}`,
    `Required dimensions: ${plan.requiredDimensions.join(', ') || 'none'}`,
  ]
  if (plan.errors.length > 0) lines.push('', `Errors: ${plan.errors.join('; ')}`)
  if (plan.warnings.length > 0) lines.push('', `Warnings: ${plan.warnings.join('; ')}`)
  lines.push(
    '',
    '| Check | Dimension | Required | Status | Command | Cwd |',
    '|---|---|---|---|---|---|',
    ...plan.checks.map(item =>
      `| ${item.id} | ${item.dimension} | ${item.required} | ${item.status}${item.skipReason ? ` (${item.skipReason})` : ''} | ` +
      `${(item.command ?? ['<skipped>']).join(' ').replaceAll('|', '\\|')} | ${item.cwd} |`),
  )
  if (plan.notes.length > 0) lines.push('', ...plan.notes.map(note => `- ${note}`))
  return lines.join('\n')
}

function renderSnapshotMarkdown(snapshot: StackSnapshotResult): string {
  const lines = [
    `# QA stack snapshot — suggested adapter **${snapshot.adapter}**`,
    '',
    `Observed: ${snapshot.observed.join(', ') || 'none'}`,
    `Frameworks/tools: ${snapshot.frameworks.join(', ') || 'none'}`,
    `Missing recommended signals: ${snapshot.missing.join(', ') || 'none'}`,
    '',
    'Suggested commands:',
    ...snapshot.suggestedCommands.map(command => `- \`${command}\``),
    '',
    'Next steps:',
    ...snapshot.nextSteps.map(step => `- ${step}`),
  ]
  return lines.join('\n')
}

export function createStackSnapshotTool(): ToolDefinition {
  return defineTool({
    name: 'qa_stack_snapshot',
    description:
      'Analyze observed repository signals (supplied as newline/comma text, e.g. paths, manifests, framework names) ' +
      'and recommend a QA suite adapter plus missing signals/next steps. This tool does not read the filesystem; ' +
      'the host shell must supply the signals.',
    parameters: {
      signals: {
        type: 'string',
        required: true,
        description: 'Observed signals such as file paths, package manifests, framework names or stack details.',
      },
    },
    output: {
      schema: JSON_OUTPUT,
      render: (_args, value) => text(renderSnapshotMarkdown(value as StackSnapshotResult)),
    },
    async execute(args) {
      return stackSnapshot(asString(args.signals))
    },
  })
}

export function createGatePlanTool(defaultProfile: ProfileName): ToolDefinition {
  return defineTool({
    name: 'qa_gate_plan',
    description:
      'Build a dry-run QA gate plan for a profile using .qa-suite.yml JSON (when provided) or the built-in adapter catalog. ' +
      'Returns selected checks, placeholder commands, required dimensions and flag-skipped checks. ' +
      'Never executes commands; run qa_gate.py --run after approval.',
    parameters: {
      profile: {
        type: 'string',
        enum: [...PROFILES],
        description: `Gate profile: ${PROFILES.join(', ')}. Defaults to the plugin config (${defaultProfile}).`,
      },
      adapter: {
        type: 'string',
        enum: [...ADAPTERS],
        description: 'Adapter for the built-in catalog when profile_json is omitted.',
      },
      profile_json: {
        type: 'string',
        description: 'Contents of .qa-suite.yml (JSON-compatible YAML) to plan from instead of the built-in catalog.',
      },
      include_network: { type: 'boolean', description: 'Show network audit checks as planned instead of skipped.' },
      include_e2e: { type: 'boolean', description: 'Show E2E checks as planned instead of skipped.' },
    },
    output: {
      schema: JSON_OUTPUT,
      render: (_args, value) => text(renderPlanMarkdown(value as GatePlanResult)),
    },
    async execute(args) {
      const requested = asString(args.profile)
      const profileName = (PROFILES as readonly string[]).includes(requested) ? requested : defaultProfile
      return planGate({
        profileName,
        adapter: asString(args.adapter) || 'generic',
        profileJson: asString(args.profile_json) || undefined,
        includeNetwork: args.include_network === true,
        includeE2e: args.include_e2e === true,
      })
    },
  })
}

export function createProfileReviewTool(): ToolDefinition {
  return defineTool({
    name: 'qa_profile_review',
    description:
      'Validate a .qa-suite.yml profile JSON for required fields, check definitions, profile references, dimensions and conditions. ' +
      'Returns errors/warnings/counts; it does not inspect the filesystem (use qa_gate.py --doctor for path checks).',
    parameters: {
      profile_json: {
        type: 'string',
        required: true,
        description: 'Contents of .qa-suite.yml (JSON-compatible YAML).',
      },
    },
    output: {
      schema: JSON_OUTPUT,
      render: (_args, value) => {
        const result = value as {
          valid: boolean
          errors: string[]
          warnings: string[]
          counts: { checks: number; profiles: number; requiredDimensions: number }
        }
        return text([
          `# QA profile review — ${result.valid ? 'VALID' : 'INVALID'}`,
          `checks=${result.counts.checks} profiles=${result.counts.profiles}`,
          ...result.errors.map(error => `- error: ${error}`),
          ...result.warnings.map(warning => `- warning: ${warning}`),
        ].join('\n'))
      },
    },
    async execute(args) {
      const parsed = parseJson(asString(args.profile_json), 'profile')
      const validation = validateProfileObject(parsed)
      const checks = parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>).checks
        : undefined
      const profiles = parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>).profiles
        : undefined
      const requiredDimensions = Object.values(profiles !== null && typeof profiles === 'object' && !Array.isArray(profiles) ? profiles as Record<string, unknown> : {})
        .flatMap(spec => spec !== null && typeof spec === 'object' && !Array.isArray(spec)
          ? (Array.isArray((spec as Record<string, unknown>).requiredDimensions) ? (spec as Record<string, unknown>).requiredDimensions as unknown[] : [])
          : [])
        .filter(item => typeof item === 'string').length
      return {
        ...validation,
        counts: {
          checks: checks !== null && typeof checks === 'object' && !Array.isArray(checks) ? Object.keys(checks).length : 0,
          profiles: profiles !== null && typeof profiles === 'object' && !Array.isArray(profiles) ? Object.keys(profiles).length : 0,
          requiredDimensions,
        },
      }
    },
  })
}

export function createEvidenceReadTool(): ToolDefinition {
  return defineTool({
    name: 'qa_evidence_read',
    description:
      'Parse and validate qa-engineering-suite evidence JSON, compute dimension statuses and enforce required-dimension verdict policy ' +
      '(failing required dimension => FAIL; missing/not_run => CONDITIONAL). Evidence is self-reported; this tool does not verify logs.',
    parameters: {
      evidence: {
        type: 'string',
        required: true,
        description: 'QA gate report.json contents (or compatible evidence JSON).',
      },
      required_dimensions: {
        type: 'string',
        description: `Optional comma-separated override: ${DIMENSIONS.join(', ')}.`,
      },
    },
    output: {
      schema: JSON_OUTPUT,
      render: (_args, value) => text(renderEvidenceMarkdown(value as EvidenceSummary)),
    },
    async execute(args) {
      const parsed = parseJson(asString(args.evidence), 'evidence')
      return analyzeEvidence(parsed, parseDimensions(args.required_dimensions))
    },
  })
}

export function createReportRenderTool(): ToolDefinition {
  return defineTool({
    name: 'qa_report_render',
    description:
      'Render a markdown QA evidence/quality-gate summary from evidence JSON with required-dimension enforcement. ' +
      'Returns the structured summary plus markdown; for the full HTML/JSON artifact run scripts/render_report.py.',
    parameters: {
      evidence: {
        type: 'string',
        required: true,
        description: 'QA gate report.json contents (or compatible evidence JSON).',
      },
      required_dimensions: {
        type: 'string',
        description: `Optional comma-separated override: ${DIMENSIONS.join(', ')}.`,
      },
    },
    output: {
      schema: JSON_OUTPUT,
      render: (_args, value) => text((value as { markdown: string }).markdown),
    },
    async execute(args) {
      const parsed = parseJson(asString(args.evidence), 'evidence')
      const summary = analyzeEvidence(parsed, parseDimensions(args.required_dimensions))
      return { ...summary, markdown: renderEvidenceMarkdown(summary) }
    },
  })
}
