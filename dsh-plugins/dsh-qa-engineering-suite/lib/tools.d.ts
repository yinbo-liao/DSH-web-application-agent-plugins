/**
 * Five deterministic, side-effect-free tools. They never read files, execute
 * processes or call the network; host tools/scripts do that behind approvals.
 */
import type { ToolDefinition } from '@deepseek-ai/dsh-tools';
import type { ProfileName } from './model.js';
export declare function createStackSnapshotTool(): ToolDefinition;
export declare function createGatePlanTool(defaultProfile: ProfileName): ToolDefinition;
export declare function createProfileReviewTool(): ToolDefinition;
export declare function createTaskReviewTool(): ToolDefinition;
export declare function createEvidenceReadTool(): ToolDefinition;
export declare function createReportRenderTool(): ToolDefinition;
//# sourceMappingURL=tools.d.ts.map