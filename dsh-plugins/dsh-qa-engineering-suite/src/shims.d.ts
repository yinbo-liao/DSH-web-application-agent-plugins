/**
 * Compile-time shims for the DSH peer packages and Node built-ins used here.
 * The emitted JavaScript imports the real packages; these declarations keep
 * the plugin buildable without a harness checkout.
 */

declare module '@deepseek-ai/cordis' {
  export interface Context {
    logger: {
      info(message: string): void
      warn(message: string): void
      error(message: string): void
    }
    tools: {
      register(tool: unknown): unknown
    }
    systemPrompt: {
      section(entry: { name: string; order?: number; text: string }): unknown
    }
    inject?(deps: string[], callback: (inner: unknown) => void): unknown
    skills?: {
      register(skill: Record<string, unknown>): (() => void) | void
    }
    addDisposer?(disposer: () => void): unknown
  }
}

declare module '@deepseek-ai/dsh-tools' {
  export interface ToolDefinition {
    readonly name: string
    readonly description: string
  }

  export interface DefineToolOptions {
    readonly name: string
    readonly description: string
    readonly parameters: Record<string, unknown>
    readonly output: {
      readonly schema: unknown
      readonly render: (args: unknown, value: unknown) => Array<{ type: 'text'; text: string }>
    }
    execute(args: Record<string, unknown>, exec: unknown): Promise<unknown>
  }

  export function defineTool(options: DefineToolOptions): ToolDefinition
}

declare module '@deepseek-ai/schemastery' {
  const Schema: any
  export default Schema
}

declare module 'node:fs' {
  export function readFileSync(path: string | URL, encoding: string): string
}

declare module 'node:url' {
  export function fileURLToPath(url: string | URL): string
}

declare class URL {
  constructor(input: string, base?: string | URL)
}

interface ImportMeta {
  readonly url: string
}
