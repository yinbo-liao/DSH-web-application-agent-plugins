/** Configuration surface for the QA engineering suite plugin. */
export declare const PLUGIN_NAME = "qa-engineering-suite";
export declare const PLUGIN_VERSION = "0.7.0";
export type ProfileName = 'quick' | 'full' | 'security' | 'e2e' | 'rag';
export interface QaSuiteConfig {
    prompt?: boolean;
    embeddedSkill?: boolean;
    stackSnapshot?: boolean;
    gatePlan?: boolean;
    profileReview?: boolean;
    taskReview?: boolean;
    evidenceRead?: boolean;
    reportRender?: boolean;
    defaultProfile?: ProfileName;
}
export type ResolvedQaSuiteConfig = Required<QaSuiteConfig>;
export declare const Config: any;
export declare function resolveConfig(config: QaSuiteConfig): ResolvedQaSuiteConfig;
//# sourceMappingURL=config.d.ts.map