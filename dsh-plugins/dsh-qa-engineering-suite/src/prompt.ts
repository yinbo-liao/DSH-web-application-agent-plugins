/** Prompt section for the QA engineering suite plugin. */

import type { ResolvedQaSuiteConfig } from './config.js'
import { PLUGIN_VERSION } from './config.js'

export function buildPromptSection(config: ResolvedQaSuiteConfig): string {
  return [
    `QA Engineering Suite v${PLUGIN_VERSION} (profile default: ${config.defaultProfile}).`,
    '',
    'Use this workflow for web-application QA, release gates, RAG/memory evaluation and evidence-backed reviews:',
    '1. Establish the project profile: read `.qa-suite.yml` (JSON-compatible YAML) or run `qa_gate.py --init` / `--doctor`.',
    '   Inspect commands before running: qa_gate is dry-run by default and requires explicit `--run`.',
    '2. Ask the user for approval before executing tests/builds, `--include-network` audits or `--include-e2e` Playwright runs.',
    '3. Query the tools when planning: qa_stack_snapshot (from observed signals), qa_gate_plan (profile checks),',
    '   qa_profile_review (validate `.qa-suite.yml`), qa_evidence_read / qa_report_render (enforce required dimensions).',
    '4. Run checks through the host shell and read real evidence under `.qa-evidence/<run>/report.json`.',
    '   The plugin tools are deterministic and side-effect-free: they do not execute commands, access the network or verify logs.',
    '5. A dimension is pass only when required checks actually ran with exit 0. Missing/not-run required dimensions => CONDITIONAL;',
    '   failing required dimensions => FAIL. Never weaken gates or fabricate evidence.',
    '6. Keep secrets out of logs/evidence; the gate uses a minimal environment allowlist, redacts secret-shaped output and hashes logs.',
    '',
    'Scripts/templates live with the embedded `qa-engineering-suite` skill (SKILL.md and references/).',
  ].join('\n')
}
