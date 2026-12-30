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
import type { Context } from '@deepseek-ai/cordis';
import type { QaSuiteConfig } from './config.js';
export declare const name = "qa-engineering-suite";
export declare const inject: readonly ["tools", "systemPrompt"];
export { Config, PLUGIN_NAME, PLUGIN_VERSION, resolveConfig } from './config.js';
export type { QaSuiteConfig, ResolvedQaSuiteConfig } from './config.js';
export { buildPromptSection } from './prompt.js';
export * from './model.js';
export { createEvidenceReadTool, createGatePlanTool, createProfileReviewTool, createReportRenderTool, createStackSnapshotTool, createTaskReviewTool, } from './tools.js';
export declare function apply(ctx: Context, config?: QaSuiteConfig): void;
//# sourceMappingURL=index.d.ts.map