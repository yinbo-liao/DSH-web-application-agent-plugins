/**
 * Side-effect-free planning, profile validation and evidence analysis.
 * Nothing in this module touches the filesystem, network or processes.
 */
export declare const DIMENSIONS: readonly ["Functional", "Security", "Reliability", "UX", "RAG Memory", "Performance"];
export type Dimension = (typeof DIMENSIONS)[number];
export declare const PROFILES: readonly ["quick", "full", "security", "e2e", "rag"];
export type ProfileName = (typeof PROFILES)[number];
export declare const ADAPTERS: readonly ["fastapi-react", "fastapi", "django", "express", "next", "vue", "generic"];
export type AdapterName = (typeof ADAPTERS)[number];
declare const CHECK_STATUSES: readonly ["planned", "passed", "failed", "skipped"];
type CheckStatus = (typeof CHECK_STATUSES)[number];
export interface CheckDefinitionInput {
    title: string;
    dimension: Dimension;
    command: string[] | null;
    cwd: string;
    required: boolean;
    env?: Record<string, string>;
    allowNetwork?: boolean;
    requiresFlag?: 'network' | 'e2e';
    timeoutSeconds?: number;
    when?: Record<string, unknown>;
}
export interface PlannedCheck extends CheckDefinitionInput {
    id: string;
}
export interface ProfileSpec {
    checks: string[];
    requiredDimensions: Dimension[];
}
export interface ProfileObject {
    version: number;
    adapter: AdapterName | string;
    project?: string;
    runtime?: Record<string, unknown>;
    checks: Record<string, Record<string, unknown>>;
    profiles: Record<string, ProfileSpec>;
}
export declare function isDimension(value: unknown): value is Dimension;
export declare function isProfileName(value: unknown): value is ProfileName;
export declare function dimensionForCheck(id: string, explicit?: unknown): Dimension;
export declare function defaultProfileForAdapter(adapterName: string): ProfileObject;
export declare function validateProfileObject(raw: unknown): {
    valid: boolean;
    errors: string[];
    warnings: string[];
    profile: ProfileObject | null;
};
export interface HostFacts {
    nodeMajor?: number;
    paths?: string[];
    commands?: string[];
}
export interface GatePlanResult {
    profile: string;
    adapter: string;
    source: string;
    valid: boolean;
    errors: string[];
    warnings: string[];
    requiredDimensions: Dimension[];
    checks: Array<{
        id: string;
        title: string;
        dimension: Dimension;
        command: string[] | null;
        cwd: string;
        required: boolean;
        status: 'planned' | 'skipped';
        skipReason: string | null;
        allowNetwork: boolean;
        requiresFlag?: 'network' | 'e2e';
        when?: Record<string, unknown>;
        conditionUnchecked?: boolean;
        timeoutSeconds?: number;
    }>;
    notes: string[];
}
export declare function planGate(options: {
    profileName?: string;
    adapter?: string;
    profileJson?: string;
    includeNetwork?: boolean;
    includeE2e?: boolean;
    hostFacts?: HostFacts;
}): GatePlanResult;
export interface StackSnapshotResult {
    adapter: AdapterName;
    signals: string[];
    observed: string[];
    frameworks: string[];
    missing: string[];
    suggestedCommands: string[];
    nextSteps: string[];
}
export declare function stackSnapshot(input: string): StackSnapshotResult;
export interface NormalizedEvidenceCheck {
    id: string;
    title: string;
    status: CheckStatus;
    required: boolean;
    dimension: Dimension;
    exitCode: number | null;
    skipReason: string | null;
}
export interface DimensionStatus {
    status: 'pass' | 'blocked' | 'fail' | 'not_run';
    notes: string;
}
export interface EvidenceSummary {
    schemaVersion: string;
    valid: boolean;
    schemaErrors: string[];
    warnings: string[];
    verdict: 'PASS' | 'CONDITIONAL' | 'FAIL';
    overall: string | null;
    profile: string | null;
    dryRun: boolean | null;
    requiredDimensions: Dimension[];
    requiredDimensionsNotPassed: Dimension[];
    dimensions: Record<Dimension, DimensionStatus>;
    checks: NormalizedEvidenceCheck[];
    failures: string[];
    skippedRequired: string[];
    selfReported: true;
    verificationNote: string;
}
export declare function analyzeEvidence(raw: unknown, requireDimensions?: string[]): EvidenceSummary;
export declare function renderEvidenceMarkdown(summary: EvidenceSummary): string;
export interface TaskReviewInput {
    taskId?: string;
    title?: string;
    acceptance?: string;
    requiredChecks?: string;
    writeScope?: string;
    changedFiles?: string;
    scopeIgnore?: string;
    evidence?: unknown;
}
export interface TaskCheckCoverage {
    required: string;
    matched: boolean;
    evidenceId: string | null;
    status: string;
}
export interface TaskReviewResult {
    taskId: string;
    title: string;
    acceptanceCriteria: string[];
    requiredChecks: string[];
    writeScope: string[];
    changedFiles: string[];
    scopeViolations: string[];
    evidenceVerdict: string | null;
    requiredCheckCoverage: TaskCheckCoverage[];
    failures: string[];
    skippedRequired: string[];
    verdict: 'PASS' | 'CONDITIONAL' | 'FAIL';
    acceptanceReviewRequired: true;
    selfReported: true;
    notes: string[];
}
export declare function reviewTask(input: TaskReviewInput): TaskReviewResult;
export {};
//# sourceMappingURL=model.d.ts.map