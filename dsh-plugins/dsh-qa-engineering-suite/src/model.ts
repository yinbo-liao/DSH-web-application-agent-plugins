/**
 * Side-effect-free planning, profile validation and evidence analysis.
 * Nothing in this module touches the filesystem, network or processes.
 */

export const DIMENSIONS = [
  'Functional',
  'Security',
  'Reliability',
  'UX',
  'RAG Memory',
  'Performance',
] as const
export type Dimension = (typeof DIMENSIONS)[number]

export const PROFILES = ['quick', 'full', 'security', 'e2e', 'rag'] as const
export type ProfileName = (typeof PROFILES)[number]

export const ADAPTERS = ['fastapi-react', 'fastapi', 'django', 'express', 'next', 'vue', 'generic'] as const
export type AdapterName = (typeof ADAPTERS)[number]

const CHECK_STATUSES = ['planned', 'passed', 'failed', 'skipped'] as const
type CheckStatus = (typeof CHECK_STATUSES)[number]

export interface CheckDefinitionInput {
  title: string
  dimension: Dimension
  command: string[] | null
  cwd: string
  required: boolean
  env?: Record<string, string>
  allowNetwork?: boolean
  requiresFlag?: 'network' | 'e2e'
  timeoutSeconds?: number
  when?: Record<string, unknown>
}

export interface PlannedCheck extends CheckDefinitionInput {
  id: string
}

export interface ProfileSpec {
  checks: string[]
  requiredDimensions: Dimension[]
}

export interface ProfileObject {
  version: number
  adapter: AdapterName | string
  project?: string
  runtime?: Record<string, unknown>
  checks: Record<string, Record<string, unknown>>
  profiles: Record<string, ProfileSpec>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string')
}

function asBoolean(value: unknown, fallback = false): boolean {
  return typeof value === 'boolean' ? value : fallback
}

export function isDimension(value: unknown): value is Dimension {
  return typeof value === 'string' && (DIMENSIONS as readonly string[]).includes(value)
}

export function isProfileName(value: unknown): value is ProfileName {
  return typeof value === 'string' && (PROFILES as readonly string[]).includes(value)
}

const DIMENSION_PREFIXES: Array<[string, Dimension]> = [
  ['secret-scan', 'Security'],
  ['pip-audit', 'Security'],
  ['npm-audit', 'Security'],
  ['backend-security', 'Security'],
  ['backend-rag', 'RAG Memory'],
  ['backend-ai', 'RAG Memory'],
  ['rag-', 'RAG Memory'],
  ['perf-', 'Performance'],
  ['load-', 'Performance'],
  ['postgres-explain', 'Performance'],
  ['frontend-', 'UX'],
  ['django-check', 'Functional'],
  ['django-tests', 'Functional'],
  ['django-migrations', 'Reliability'],
  ['node-backend-test', 'Functional'],
  ['node-backend-lint', 'Functional'],
  ['backend-', 'Functional'],
  ['compose-config', 'Reliability'],
  ['alembic-', 'Reliability'],
]

export function dimensionForCheck(id: string, explicit?: unknown): Dimension {
  if (isDimension(explicit)) return explicit
  for (const [prefix, dim] of DIMENSION_PREFIXES) {
    if (id.startsWith(prefix)) return dim
  }
  if (id.includes('rag') || id.startsWith('backend-ai')) return 'RAG Memory'
  return 'Functional'
}

// ---------------------------------------------------------------------------
// Profile catalog / validation / gate planning
// ---------------------------------------------------------------------------

function check(
  title: string,
  dimension: Dimension,
  command: string[] | null,
  options: Partial<Omit<CheckDefinitionInput, 'title' | 'dimension' | 'command'>> = {},
): CheckDefinitionInput {
  return {
    title,
    dimension,
    command,
    cwd: options.cwd ?? '.',
    required: options.required ?? true,
    ...(options.env === undefined ? {} : { env: options.env }),
    ...(options.allowNetwork === undefined ? {} : { allowNetwork: options.allowNetwork }),
    ...(options.requiresFlag === undefined ? {} : { requiresFlag: options.requiresFlag }),
    ...(options.timeoutSeconds === undefined ? {} : { timeoutSeconds: options.timeoutSeconds }),
    ...(options.when === undefined ? {} : { when: options.when }),
  }
}

const BACKEND_TEST_ENV: Record<string, string> = {
  DB_TYPE: 'sqlite',
  ENVIRONMENT: 'development',
  SECRET_KEY: 'qa-test-secret-key',
  DEFAULT_ADMIN_PASSWORD: 'admin123',
  ALLOWED_HOSTS: 'testserver,localhost,127.0.0.1',
}

function frontendChecks(adapter: AdapterName): Record<string, CheckDefinitionInput> {
  const checks: Record<string, CheckDefinitionInput> = {
    'frontend-typecheck': check('Frontend TypeScript check', 'UX', ['npx', 'tsc', '--noEmit'], {
      cwd: 'frontend',
      when: { pathExists: 'frontend/node_modules' },
    }),
    'frontend-build': check('Frontend production build', 'UX', ['npm', 'run', 'build'], {
      cwd: 'frontend',
      when: { pathExists: 'frontend/node_modules' },
    }),
    'frontend-bundle-budget': check('Frontend bundle gzip budget', 'UX', ['node', 'scripts/check_bundle.js', '--dir', 'build'], {
      cwd: 'frontend',
      required: false,
      when: { pathExistsAll: ['frontend/node_modules', 'frontend/scripts/check_bundle.js'] },
    }),
    'frontend-unit': check('Frontend unit tests', 'UX', ['npm', 'test', '--', '--watchAll=false'], {
      cwd: 'frontend',
      required: false,
      env: { CI: 'true' },
      when:
        adapter === 'fastapi-react' || adapter === 'fastapi'
          ? { pathExists: 'frontend/node_modules', nodeMajorIn: [18, 19, 20] }
          : { pathExists: 'frontend/node_modules' },
    }),
    'frontend-e2e-list': check('Playwright test discovery', 'UX', ['npx', 'playwright', 'test', '--list'], {
      cwd: 'frontend',
      required: false,
      requiresFlag: 'e2e',
      when: { pathExists: 'frontend/node_modules' },
    }),
    'frontend-e2e-login': check('Playwright login spec (needs local stack)', 'UX', ['npx', 'playwright', 'test', 'e2e/login.spec.ts'], {
      cwd: 'frontend',
      required: false,
      requiresFlag: 'e2e',
      when: { pathExists: 'frontend/node_modules' },
    }),
    'npm-audit': check('npm production dependency audit (network)', 'Security', ['npm', 'audit', '--omit=dev', '--audit-level=high'], {
      cwd: 'frontend',
      required: false,
      allowNetwork: true,
      requiresFlag: 'network',
      when: { pathExists: 'frontend/node_modules' },
    }),
  }
  return checks
}

function buildCatalog(adapter: AdapterName): Record<string, CheckDefinitionInput> {
  const checks: Record<string, CheckDefinitionInput> = {
    'stack-check': check('Stack detector (read-only)', 'Functional', ['{suite_python}', '{scripts}/check_stack.py', '--root', '{root}', '--json'], {
      required: false,
      timeoutSeconds: 60,
    }),
    'secret-scan': check('Secret scan (redacted)', 'Security', ['{suite_python}', '{scripts}/scan_secrets.py', '--root', '{root}', '--json'], {
      required: true,
      timeoutSeconds: 120,
    }),
  }
  if (adapter === 'fastapi-react' || adapter === 'fastapi') {
    Object.assign(checks, {
      'backend-syntax': check('Backend syntax compile', 'Functional', ['{python}', '-c', "import pathlib; [compile(p.read_text(encoding='utf-8'), str(p), 'exec') for p in list(pathlib.Path('app').rglob('*.py'))]; print('py_compile ok')"], {
        cwd: 'backend',
        env: BACKEND_TEST_ENV,
      }),
      'backend-pytest': check('Backend pytest (quick)', 'Functional', ['{python}', '-m', 'pytest', 'tests', '-q'], {
        cwd: 'backend', env: BACKEND_TEST_ENV,
      }),
      'backend-coverage': check('Backend pytest + coverage floor 55%', 'Functional', ['{python}', '-m', 'pytest', 'tests', '-q', '--cov=app', '--cov-report=term-missing', '--cov-fail-under=55'], {
        cwd: 'backend', env: BACKEND_TEST_ENV,
      }),
      'alembic-offline-sql': check('Alembic offline SQL render (read-only)', 'Reliability', ['{python}', '-m', 'alembic', 'upgrade', 'head', '--sql'], {
        cwd: 'backend', env: BACKEND_TEST_ENV, when: { pathExists: 'backend/alembic.ini' },
      }),
      'backend-ai-eval': check('Offline AI/RAG golden eval (fake mode)', 'RAG Memory', ['{python}', 'scripts/ai_eval.py', '--mode', 'fake'], {
        cwd: 'backend', env: BACKEND_TEST_ENV, when: { pathExists: 'backend/scripts/ai_eval.py' },
      }),
      'rag-readiness': check('RAG/memory evaluation readiness report', 'RAG Memory', ['{suite_python}', '{scripts}/rag_eval_readiness.py', '--root', '{root}', '--json'], {
        required: false, when: { pathExists: 'backend/app' },
      }),
      'backend-rag-tests': check('RAG / memory / eval backend tests', 'RAG Memory', ['{python}', '-m', 'pytest', 'tests/test_rag_service.py', 'tests/test_ai_memory.py', 'tests/test_ai_eval.py', 'tests/test_ai_legacy_guards.py', '-q'], {
        cwd: 'backend', env: BACKEND_TEST_ENV,
      }),
      'backend-security-tests': check('Backend security/authz tests', 'Security', ['{python}', '-m', 'pytest', 'tests/test_authorization.py', 'tests/test_health_and_auth.py', 'tests/test_rate_limit.py', 'tests/test_login_lockout.py', 'tests/test_token_lifecycle.py', 'tests/test_security_startup.py', '-q'], {
        cwd: 'backend', env: BACKEND_TEST_ENV,
      }),
      'pip-audit': check('Python dependency audit (network)', 'Security', ['{python}', '-m', 'pip_audit', '-r', 'requirements.txt', '--strict', '--desc', 'on'], {
        required: false, allowNetwork: true, requiresFlag: 'network',
      }),
    })
  } else if (adapter === 'django') {
    Object.assign(checks, {
      'django-check': check('Django system check', 'Functional', ['{python}', 'manage.py', 'check']),
      'django-migrations': check('Django missing migrations check', 'Reliability', ['{python}', 'manage.py', 'makemigrations', '--check', '--dry-run']),
      'django-tests': check('Django test suite', 'Functional', ['{python}', 'manage.py', 'test']),
      'pip-audit': check('Python dependency audit (network)', 'Security', ['{python}', '-m', 'pip_audit', '-r', 'requirements.txt', '--strict', '--desc', 'on'], {
        required: false, allowNetwork: true, requiresFlag: 'network',
      }),
    })
  } else if (adapter === 'express' || adapter === 'next' || adapter === 'vue') {
    Object.assign(checks, {
      'node-backend-test': check('Node test suite', 'Functional', ['npm', 'test'], { cwd: adapter === 'express' ? 'backend' : '.' }),
      'node-backend-lint': check('Node lint', 'Functional', ['npm', 'run', 'lint'], {
        cwd: adapter === 'express' ? 'backend' : '.', required: false,
      }),
      'frontend-build': check('Application production build', 'UX', ['npm', 'run', 'build']),
      'frontend-unit': check('Application unit tests', 'UX', ['npm', 'test'], {
        required: false, env: { CI: 'true' },
      }),
    })
  }
  if (adapter === 'fastapi-react' || adapter === 'fastapi' || adapter === 'django' || adapter === 'generic') {
    Object.assign(checks, frontendChecks(adapter))
  }
  if (adapter !== 'express') {
    checks['compose-config'] = check('Docker Compose config validation', 'Reliability', ['docker', 'compose', 'config', '-q'], {
      required: false, when: { commandExists: 'docker' },
    })
  }
  return checks
}

function buildProfiles(checks: Record<string, CheckDefinitionInput>): Record<string, ProfileSpec> {
  const pick = (ids: string[]): string[] => ids.filter(id => id in checks)
  const hasFrontendUx = Object.keys(checks).some(id => id.startsWith('frontend') && checks[id]?.dimension === 'UX')
  return {
    quick: {
      checks: pick(['stack-check', 'secret-scan', 'backend-syntax', 'backend-pytest', 'django-check', 'node-backend-test', 'frontend-typecheck']),
      requiredDimensions: ['Functional', 'Security', ...(hasFrontendUx ? (['UX'] as Dimension[]) : [])],
    },
    full: {
      checks: pick([
        'stack-check', 'secret-scan', 'backend-syntax', 'backend-pytest', 'backend-coverage',
        'alembic-offline-sql', 'backend-ai-eval', 'rag-readiness', 'django-check', 'django-migrations',
        'django-tests', 'node-backend-test', 'node-backend-lint', 'frontend-typecheck',
        'frontend-build', 'frontend-bundle-budget', 'frontend-unit', 'compose-config',
      ]),
      requiredDimensions: ['Functional', 'Security', 'Reliability', 'UX', 'RAG Memory', 'Performance'],
    },
    security: {
      checks: pick([
        'stack-check', 'secret-scan', 'backend-security-tests', 'pip-audit',
        'frontend-typecheck', 'frontend-build', 'npm-audit',
      ]),
      requiredDimensions: ['Security'],
    },
    e2e: {
      checks: pick([
        'stack-check', 'secret-scan', 'backend-pytest', 'django-tests', 'frontend-typecheck',
        'frontend-e2e-list', 'frontend-e2e-login',
      ]),
      requiredDimensions: ['UX'],
    },
    rag: {
      checks: pick(['stack-check', 'secret-scan', 'backend-rag-tests', 'backend-ai-eval', 'rag-readiness']),
      requiredDimensions: ['RAG Memory'],
    },
  }
}

export function defaultProfileForAdapter(adapterName: string): ProfileObject {
  const adapter: AdapterName = (ADAPTERS as readonly string[]).includes(adapterName)
    ? (adapterName as AdapterName)
    : 'generic'
  const checks = buildCatalog(adapter)
  const profiles = buildProfiles(checks)
  return {
    version: 1,
    adapter,
    project: 'project',
    runtime: {
      pythonCandidates: [
        'backend/venv/Scripts/python.exe',
        'backend/venv/bin/python',
        '.venv/Scripts/python.exe',
        '.venv/bin/python',
        'python3',
        'python',
      ],
      env: {
        passThrough: ['E2E_EMAIL', 'E2E_PASSWORD', 'E2E_VISITOR_EMAIL', 'E2E_VISITOR_PASSWORD', 'E2E_BASE_URL'],
        set: {},
      },
    },
    checks: Object.fromEntries(
      Object.entries(checks).map(([id, def]) => [id, { id, ...def } as unknown as Record<string, unknown>]),
    ),
    profiles,
  }
}

export function validateProfileObject(raw: unknown): {
  valid: boolean
  errors: string[]
  warnings: string[]
  profile: ProfileObject | null
} {
  const errors: string[] = []
  const warnings: string[] = []
  if (!isRecord(raw)) {
    return { valid: false, errors: ['profile must be a JSON object'], warnings, profile: null }
  }
  if (raw.version !== 1) errors.push('version must be 1')
  const adapter = raw.adapter
  if (typeof adapter !== 'string') {
    errors.push('adapter must be a string')
  } else if (!(ADAPTERS as readonly string[]).includes(adapter)) {
    warnings.push(`adapter "${adapter}" is not one of ${ADAPTERS.join(', ')}; generic commands will be used`)
  }
  if (!isRecord(raw.checks) || Object.keys(raw.checks).length === 0) {
    errors.push('checks must be a non-empty object mapping check-id -> definition')
  }
  if (!isRecord(raw.profiles)) errors.push('profiles must be an object')
  const checks = isRecord(raw.checks) ? raw.checks : {}
  const profiles = isRecord(raw.profiles) ? raw.profiles : {}
  const allowedWhen = new Set(['pathExists', 'pathExistsAll', 'pathExistsAny', 'commandExists', 'nodeMajorIn'])
  for (const [cid, definition] of Object.entries(checks)) {
    if (!isRecord(definition)) {
      errors.push(`check "${cid}" must be an object`)
      continue
    }
    if (typeof definition.title !== 'string' || definition.title.length === 0) {
      errors.push(`check "${cid}" needs a non-empty title`)
    }
    if (!isDimension(definition.dimension)) {
      errors.push(`check "${cid}" has invalid dimension ${JSON.stringify(definition.dimension)}`)
    }
    const command = definition.command
    if (command !== null && command !== undefined) {
      if (!Array.isArray(command) || command.length === 0 || !command.every(part => typeof part === 'string')) {
        errors.push(`check "${cid}" command must be a non-empty string array`)
      }
    }
    if (typeof definition.cwd !== 'undefined' && typeof definition.cwd !== 'string') {
      errors.push(`check "${cid}" cwd must be a string`)
    }
    if (definition.when !== undefined) {
      if (!isRecord(definition.when)) {
        errors.push(`check "${cid}" when must be an object`)
      } else {
        for (const key of Object.keys(definition.when)) {
          if (!allowedWhen.has(key)) errors.push(`check "${cid}" has unsupported when condition "${key}"`)
        }
      }
    }
    if (definition.requiresFlag !== undefined && definition.requiresFlag !== 'network' && definition.requiresFlag !== 'e2e') {
      errors.push(`check "${cid}" requiresFlag must be "network" or "e2e"`)
    }
  }
  for (const required of ['quick', 'full', 'security', 'rag']) {
    if (!(required in profiles)) errors.push(`profiles missing required entry "${required}"`)
  }
  for (const [pname, spec] of Object.entries(profiles)) {
    if (!(PROFILES as readonly string[]).includes(pname)) {
      warnings.push(`unknown profile "${pname}"; qa_gate only accepts ${PROFILES.join(', ')}`)
    }
    if (!isRecord(spec)) {
      errors.push(`profile "${pname}" must be an object`)
      continue
    }
    for (const cid of asStringArray(spec.checks)) {
      if (!(cid in checks)) errors.push(`profile "${pname}" references unknown check "${cid}"`)
    }
    const dims = spec.requiredDimensions
    if (!Array.isArray(dims) || !dims.every(isDimension)) {
      errors.push(`profile "${pname}" requiredDimensions must be a subset of ${DIMENSIONS.join(', ')}`)
    }
  }
  if (raw.runtime !== undefined) {
    if (!isRecord(raw.runtime)) errors.push('runtime must be an object')
    else if (raw.runtime.env !== undefined && !isRecord(raw.runtime.env)) errors.push('runtime.env must be an object')
  }
  const profile = errors.length === 0 ? (raw as unknown as ProfileObject) : (raw as unknown as ProfileObject)
  return { valid: errors.length === 0, errors, warnings, profile }
}

export interface HostFacts {
  nodeMajor?: number
  paths?: string[]
  commands?: string[]
}

export interface GatePlanResult {
  profile: string
  adapter: string
  source: string
  valid: boolean
  errors: string[]
  warnings: string[]
  requiredDimensions: Dimension[]
  checks: Array<{
    id: string
    title: string
    dimension: Dimension
    command: string[] | null
    cwd: string
    required: boolean
    status: 'planned' | 'skipped'
    skipReason: string | null
    allowNetwork: boolean
    requiresFlag?: 'network' | 'e2e'
    when?: Record<string, unknown>
    conditionUnchecked?: boolean
    timeoutSeconds?: number
  }>
  notes: string[]
}

function hostPathExists(facts: HostFacts, target: string): boolean {
  const paths = facts.paths ?? []
  const normalizedTarget = target.replaceAll('\\', '/').replace(/^\.\//, '')
  return paths.some(item => {
    const normalized = item.replaceAll('\\', '/').replace(/^\.\//, '').replace(/\/+$/, '')
    return normalized === normalizedTarget || normalizedTarget.startsWith(`${normalized}/`) ||
      normalized.startsWith(`${normalizedTarget}/`)
  })
}

function evaluateHostCondition(
  when: Record<string, unknown>,
  facts: HostFacts | undefined,
  checkId: string,
): { skipReason: string | null; unchecked: boolean } {
  let unchecked = false
  if (typeof when.pathExists === 'string') {
    if (facts?.paths) {
      if (!hostPathExists(facts, when.pathExists)) return { skipReason: `missing path: ${when.pathExists}`, unchecked: false }
    } else {
      unchecked = true
    }
  }
  if (Array.isArray(when.pathExistsAll)) {
    const requirements = when.pathExistsAll.filter((item): item is string => typeof item === 'string')
    if (facts?.paths) {
      const missing = requirements.filter(item => !hostPathExists(facts, item))
      if (missing.length > 0) return { skipReason: `missing path(s): ${missing.join(', ')}`, unchecked: false }
    } else if (requirements.length > 0) {
      unchecked = true
    }
  }
  if (Array.isArray(when.pathExistsAny)) {
    const requirements = when.pathExistsAny.filter((item): item is string => typeof item === 'string')
    if (facts?.paths) {
      if (requirements.length > 0 && !requirements.some(item => hostPathExists(facts, item))) {
        return { skipReason: `none of the paths exist: ${requirements.join(', ')}`, unchecked: false }
      }
    } else if (requirements.length > 0) {
      unchecked = true
    }
  }
  if (typeof when.commandExists === 'string') {
    if (facts?.commands) {
      if (!facts.commands.includes(when.commandExists)) return { skipReason: `${when.commandExists} CLI not found`, unchecked: false }
    } else {
      unchecked = true
    }
  }
  if (Array.isArray(when.nodeMajorIn)) {
    const allowed = when.nodeMajorIn.filter((item): item is number => typeof item === 'number')
    if (typeof facts?.nodeMajor === 'number') {
      if (!allowed.includes(facts.nodeMajor)) {
        if (checkId === 'frontend-unit') {
          return {
            skipReason: `Node ${facts.nodeMajor} detected; CRA 5/Jest 27 requires Node 18-20 (see references/frontend-react.md)`,
            unchecked: false,
          }
        }
        return {
          skipReason: `Node ${facts.nodeMajor} detected; requires Node ${allowed.join(', ')}`,
          unchecked: false,
        }
      }
    } else if (allowed.length > 0) {
      unchecked = true
    }
  }
  return { skipReason: null, unchecked }
}

export function planGate(options: {
  profileName?: string
  adapter?: string
  profileJson?: string
  includeNetwork?: boolean
  includeE2e?: boolean
  hostFacts?: HostFacts
}): GatePlanResult {
  const profileName = options.profileName ?? 'quick'
  const includeNetwork = options.includeNetwork ?? false
  const includeE2e = options.includeE2e ?? false
  const errors: string[] = []
  const warnings: string[] = []
  let profile: ProfileObject | null = null
  let source = 'built-in-catalog'
  if (options.profileJson) {
    try {
      const parsed: unknown = JSON.parse(options.profileJson)
      const validation = validateProfileObject(parsed)
      errors.push(...validation.errors)
      warnings.push(...validation.warnings)
      profile = validation.profile
      source = 'profile-json'
    } catch (error) {
      errors.push(`profile JSON parse error: ${error instanceof Error ? error.message : String(error)}`)
    }
  } else {
    profile = defaultProfileForAdapter(options.adapter ?? 'generic')
  }
  if (!isProfileName(profileName)) errors.push(`unknown profile "${profileName}"`)
  if (!profile) {
    return {
      profile: profileName, adapter: options.adapter ?? 'generic', source, valid: false,
      errors, warnings, requiredDimensions: [], checks: [], notes: [],
    }
  }
  const spec = profile.profiles[profileName]
  if (!spec) {
    errors.push(`profile "${profileName}" is not defined in the project profile`)
  }
  const selected = spec?.checks ?? []
  const requiredDimensions = Array.isArray(spec?.requiredDimensions)
    ? spec.requiredDimensions.filter(isDimension)
    : []
  const checks = selected.map(id => {
    const definition = profile.checks[id] ?? {}
    const dimension = dimensionForCheck(id, definition.dimension)
    const command = Array.isArray(definition.command)
      ? definition.command.filter((part): part is string => typeof part === 'string')
      : definition.command === null ? null : null
    const rawRequiresFlag = definition.requiresFlag
    const requiresFlag: 'network' | 'e2e' | undefined =
      rawRequiresFlag === 'network' || rawRequiresFlag === 'e2e' ? rawRequiresFlag : undefined
    let skipReason: string | null = null
    let conditionUnchecked = false
    if (requiresFlag === 'network' && !includeNetwork) {
      skipReason = 'network check disabled; pass --include-network to enable'
    } else if (requiresFlag === 'e2e' && !includeE2e) {
      skipReason = 'E2E disabled; pass --include-e2e with a running stack and browsers'
    } else if (command === null) {
      skipReason = 'check is marked skipped in the project profile'
    }
    if (skipReason === null && isRecord(definition.when)) {
      const condition = evaluateHostCondition(definition.when, options.hostFacts, id)
      skipReason = condition.skipReason
      conditionUnchecked = condition.unchecked
    }
    return {
      id,
      title: asString(definition.title, id),
      dimension,
      command,
      cwd: asString(definition.cwd, '.'),
      required: asBoolean(definition.required, true),
      status: skipReason ? ('skipped' as const) : ('planned' as const),
      skipReason,
      allowNetwork: asBoolean(definition.allowNetwork, requiresFlag === 'network'),
      ...(requiresFlag === undefined ? {} : { requiresFlag }),
      ...(isRecord(definition.when) ? { when: definition.when } : {}),
      ...(conditionUnchecked ? { conditionUnchecked: true } : {}),
      ...(typeof definition.timeoutSeconds === 'number' ? { timeoutSeconds: definition.timeoutSeconds } : {}),
    }
  })
  const notes = [
    'Commands/placeholders are resolved and file conditions are evaluated by qa_gate.py: {python}, {suite_python}, {scripts}, {root}.',
    'Host facts (node_major/available_paths/available_commands) let this planner evaluate when-conditions; otherwise conditions are marked conditionUnchecked.',
    'Dry-run only: this tool never executes commands; run qa_gate.py --run after approval.',
  ]
  return {
    profile: profileName,
    adapter: asString(profile.adapter, options.adapter ?? 'generic'),
    source,
    valid: errors.length === 0,
    errors,
    warnings,
    requiredDimensions,
    checks,
    notes,
  }
}

// ---------------------------------------------------------------------------
// Stack snapshot (from supplied signals, never reads disk)
// ---------------------------------------------------------------------------

export interface StackSnapshotResult {
  adapter: AdapterName
  signals: string[]
  observed: string[]
  frameworks: string[]
  missing: string[]
  suggestedCommands: string[]
  nextSteps: string[]
}

export function stackSnapshot(input: string): StackSnapshotResult {
  const lines = input
    .split(/[\n,;]+/)
    .map(item => item.trim())
    .filter(item => item.length > 0)
  const normalized = lines.map(item => item.toLowerCase().replaceAll('\\', '/'))
  const joined = normalized.join('\n')
  const has = (needle: string): boolean => joined.includes(needle)
  const frameworks: string[] = []
  for (const name of ['fastapi', 'django', 'flask', 'express', 'next', 'vue', 'react', 'vite', 'playwright', 'pytest', 'sqlalchemy', 'alembic', 'postgresql', 'sqlite', 'docker']) {
    if (has(name)) frameworks.push(name)
  }
  let adapter: AdapterName = 'generic'
  if (has('manage.py') || has('django')) adapter = 'django'
  else if (has('next')) adapter = 'next'
  else if (has('vue')) adapter = 'vue'
  else if (has('express')) adapter = 'express'
  else if (has('fastapi') && has('react')) adapter = 'fastapi-react'
  else if (has('fastapi')) adapter = 'fastapi'
  const observed: string[] = []
  for (const [needle, label] of [
    ['backend/app', 'backend application package'],
    ['backend/tests', 'backend test suite'],
    ['backend/requirements.txt', 'Python requirements'],
    ['manage.py', 'Django manage.py'],
    ['frontend/package.json', 'frontend package manifest'],
    ['playwright.config', 'Playwright config'],
    ['alembic.ini', 'Alembic config'],
    ['frontend/scripts/check_bundle.js', 'bundle budget script'],
    ['.github/workflows', 'CI workflows'],
    ['docker-compose', 'Docker Compose'],
  ] as const) {
    if (has(needle)) observed.push(label)
  }
  const requiredSignals: Record<AdapterName, Array<[string, string]>> = {
    'fastapi-react': [['fastapi', 'FastAPI backend'], ['react', 'React frontend'], ['playwright.config', 'Playwright E2E']],
    fastapi: [['fastapi', 'FastAPI backend'], ['pytest', 'pytest tests']],
    django: [['manage.py', 'manage.py'], ['django', 'Django dependency']],
    express: [['express', 'Express dependency'], ['package.json', 'Node package manifest']],
    next: [['next', 'Next.js dependency'], ['package.json', 'Node package manifest']],
    vue: [['vue', 'Vue dependency'], ['package.json', 'Node package manifest']],
    generic: [['requirements.txt', 'dependency manifest or package.json']],
  }
  const missing = requiredSignals[adapter]
    .filter(([needle]) => !has(needle))
    .map(([, label]) => label)
  const suggestedCommands = [
    'python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --init',
    'python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --doctor',
    'python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick',
  ]
  return {
    adapter,
    signals: lines.slice(0, 80),
    observed,
    frameworks,
    missing,
    suggestedCommands,
    nextSteps: [
      'Compare the detected adapter with your actual stack and edit the generated .qa-suite.yml commands.',
      'Keep requiredDimensions honest: missing measurements are not_run, never pass.',
      'Run qa_gate --run only after operator approval; network/E2E checks need explicit flags.',
    ],
  }
}

// ---------------------------------------------------------------------------
// Evidence analysis and markdown rendering
// ---------------------------------------------------------------------------

export interface NormalizedEvidenceCheck {
  id: string
  title: string
  status: CheckStatus
  required: boolean
  dimension: Dimension
  exitCode: number | null
  skipReason: string | null
}

export interface DimensionStatus {
  status: 'pass' | 'blocked' | 'fail' | 'not_run'
  notes: string
}

export interface EvidenceSummary {
  schemaVersion: string
  valid: boolean
  schemaErrors: string[]
  warnings: string[]
  verdict: 'PASS' | 'CONDITIONAL' | 'FAIL'
  overall: string | null
  profile: string | null
  dryRun: boolean | null
  requiredDimensions: Dimension[]
  requiredDimensionsNotPassed: Dimension[]
  dimensions: Record<Dimension, DimensionStatus>
  checks: NormalizedEvidenceCheck[]
  failures: string[]
  skippedRequired: string[]
  selfReported: true
  verificationNote: string
}

export function analyzeEvidence(raw: unknown, requireDimensions?: string[]): EvidenceSummary {
  const schemaErrors: string[] = []
  const warnings: string[] = []
  let record: Record<string, unknown> = {}
  if (!isRecord(raw)) {
    schemaErrors.push('evidence must be a JSON object')
  } else {
    record = raw
  }
  if (record.schemaVersion !== undefined && record.schemaVersion !== 'qa-evidence-v1') {
    schemaErrors.push(`schemaVersion must be "qa-evidence-v1" (got ${JSON.stringify(record.schemaVersion)})`)
  }
  if (record.suite !== undefined && record.suite !== 'qa-engineering-suite') {
    schemaErrors.push(`suite must be "qa-engineering-suite" (got ${JSON.stringify(record.suite)})`)
  }
  if (Array.isArray(record.freshnessWarnings)) {
    for (const warning of record.freshnessWarnings) {
      if (typeof warning === 'string') warnings.push(warning)
    }
  }
  const profile = typeof record.profile === 'string' ? record.profile : null
  if (profile !== null && !isProfileName(profile)) {
    schemaErrors.push(`profile must be one of ${PROFILES.join(', ')} (got ${profile})`)
  }
  if (!Array.isArray(record.checks)) {
    schemaErrors.push('checks must be an array')
  }
  const rawChecks = Array.isArray(record.checks) ? record.checks : []
  const checks: NormalizedEvidenceCheck[] = []
  rawChecks.forEach((entry, index) => {
    if (!isRecord(entry)) {
      schemaErrors.push(`checks[${index}] must be an object`)
      return
    }
    const id = typeof entry.id === 'string' && entry.id.length > 0 ? entry.id : ''
    if (!id) schemaErrors.push(`checks[${index}].id must be a non-empty string`)
    const status = typeof entry.status === 'string' && (CHECK_STATUSES as readonly string[]).includes(entry.status)
      ? (entry.status as CheckStatus)
      : null
    if (!status) {
      schemaErrors.push(`checks[${index}].status must be one of ${CHECK_STATUSES.join(', ')}`)
    }
    const required = typeof entry.required === 'boolean' ? entry.required : false
    if (typeof entry.required !== 'boolean') {
      schemaErrors.push(`checks[${index}].required must be a boolean`)
    }
    const dimension = dimensionForCheck(id, entry.dimension)
    if (entry.dimension !== undefined && !isDimension(entry.dimension)) {
      schemaErrors.push(`checks[${index}].dimension is invalid: ${JSON.stringify(entry.dimension)}`)
    }
    checks.push({
      id: id || `checks[${index}]`,
      title: asString(entry.title, id || `check ${index}`),
      status: status ?? 'failed',
      required,
      dimension,
      exitCode: typeof entry.exitCode === 'number' ? entry.exitCode : null,
      skipReason: typeof entry.skipReason === 'string' ? entry.skipReason : null,
    })
  })
  const dimensions = Object.fromEntries(
    DIMENSIONS.map(dim => [dim, { status: 'not_run', notes: 'no evidence supplied' }]),
  ) as Record<Dimension, DimensionStatus>
  for (const dim of DIMENSIONS) {
    const items = checks.filter(checkItem => checkItem.dimension === dim)
    if (items.length === 0) continue
    const statuses = items.map(item => item.status)
    let status: DimensionStatus['status'] = 'pass'
    if (statuses.includes('failed')) status = 'fail'
    else if (items.some(item => item.required && (item.status === 'skipped' || item.status === 'planned'))) status = 'blocked'
    else if (statuses.every(itemStatus => itemStatus === 'skipped' || itemStatus === 'planned')) status = 'not_run'
    dimensions[dim] = {
      status,
      notes: items.map(item => `${item.id}=${item.status}`).join('; '),
    }
  }
  let requiredDimensions: Dimension[]
  if (requireDimensions !== undefined) {
    const invalid = requireDimensions.filter(item => !isDimension(item))
    for (const item of invalid) schemaErrors.push(`requiredDimensions entry is invalid: ${JSON.stringify(item)}`)
    requiredDimensions = requireDimensions.filter(isDimension)
  } else if (Array.isArray(record.requiredDimensions)) {
    for (const item of record.requiredDimensions) {
      if (!isDimension(item)) warnings.push(`ignoring unknown required dimension ${JSON.stringify(item)}`)
    }
    requiredDimensions = record.requiredDimensions.filter(isDimension)
  } else {
    requiredDimensions = []
  }
  const overall = typeof record.overall === 'string' ? record.overall : null
  if (overall !== null && !['planned', 'pass', 'blocked', 'fail'].includes(overall)) {
    schemaErrors.push(`overall must be planned, pass, blocked or fail (got ${overall})`)
  }
  const dryRun = typeof record.dryRun === 'boolean' ? record.dryRun : null
  const rawVerdict = typeof record.verdict === 'string' ? record.verdict.toUpperCase() : null
  let verdict: EvidenceSummary['verdict']
  if (anyDimensionFail(dimensions) || overall === 'fail' || rawVerdict === 'FAIL') {
    verdict = 'FAIL'
  } else if (schemaErrors.length > 0) {
    verdict = 'CONDITIONAL'
  } else if (overall === 'pass' || rawVerdict === 'PASS') {
    verdict = 'PASS'
  } else if (overall === null && rawVerdict === null && checks.length > 0 && checks.every(item => item.status === 'passed')) {
    verdict = 'PASS'
  } else {
    verdict = 'CONDITIONAL'
  }
  const requiredDimensionsNotPassed: Dimension[] = []
  for (const dim of requiredDimensions) {
    const status = dimensions[dim].status
    if (status === 'fail') {
      verdict = 'FAIL'
      requiredDimensionsNotPassed.push(dim)
    } else if (status !== 'pass') {
      requiredDimensionsNotPassed.push(dim)
      if (verdict === 'PASS') verdict = 'CONDITIONAL'
    }
  }
  if (dryRun === true && verdict === 'PASS') verdict = 'CONDITIONAL'
  return {
    schemaVersion: 'qa-evidence-v1',
    valid: schemaErrors.length === 0,
    schemaErrors,
    warnings,
    verdict,
    overall,
    profile,
    dryRun,
    requiredDimensions,
    requiredDimensionsNotPassed,
    dimensions,
    checks,
    failures: checks.filter(item => item.status === 'failed').map(item => item.id),
    skippedRequired: checks
      .filter(item => item.required && (item.status === 'skipped' || item.status === 'planned'))
      .map(item => item.id),
    selfReported: true,
    verificationNote:
      'Evidence is self-reported by the local runner. This tool validates structure and dimension policy; a coordinator/CI must independently verify logs and commits.',
  }
}

function anyDimensionFail(dimensions: Record<Dimension, DimensionStatus>): boolean {
  return Object.values(dimensions).some(item => item.status === 'fail')
}

export function renderEvidenceMarkdown(summary: EvidenceSummary): string {
  const lines = [
    `# QA evidence summary — **${summary.verdict}**`,
    '',
    `- schema valid: ${summary.valid}${summary.schemaErrors.length ? ` (${summary.schemaErrors.join('; ')})` : ''}`,
    `- profile: ${summary.profile ?? 'unknown'}`,
    `- runner overall: ${summary.overall ?? 'unknown'} · dryRun: ${summary.dryRun === null ? 'unknown' : String(summary.dryRun)}`,
    `- required dimensions: ${summary.requiredDimensions.join(', ') || 'none'}`,
    `- required dimensions not passed: ${summary.requiredDimensionsNotPassed.join(', ') || 'none'}`,
    '',
    '| Dimension | Status | Notes |',
    '|---|---|---|',
    ...DIMENSIONS.map(dim => `| ${dim} | ${summary.dimensions[dim].status} | ${summary.dimensions[dim].notes.replaceAll('|', '\\|')} |`),
  ]
  if (summary.failures.length > 0) {
    lines.push('', `Failures: ${summary.failures.join(', ')}`)
  }
  if (summary.skippedRequired.length > 0) {
    lines.push('', `Required checks not executed: ${summary.skippedRequired.join(', ')}`)
  }
  lines.push('', `> ${summary.verificationNote}`)
  return lines.join('\n')
}

// ---------------------------------------------------------------------------
// Task / Team Relay review (pure; caller supplies task + changed files + evidence)
// ---------------------------------------------------------------------------

export interface TaskReviewInput {
  taskId?: string
  title?: string
  acceptance?: string
  requiredChecks?: string
  writeScope?: string
  changedFiles?: string
  scopeIgnore?: string
  evidence?: unknown
}

export interface TaskCheckCoverage {
  required: string
  matched: boolean
  evidenceId: string | null
  status: string
}

export interface TaskReviewResult {
  taskId: string
  title: string
  acceptanceCriteria: string[]
  requiredChecks: string[]
  writeScope: string[]
  changedFiles: string[]
  scopeViolations: string[]
  evidenceVerdict: string | null
  requiredCheckCoverage: TaskCheckCoverage[]
  failures: string[]
  skippedRequired: string[]
  verdict: 'PASS' | 'CONDITIONAL' | 'FAIL'
  acceptanceReviewRequired: true
  selfReported: true
  notes: string[]
}

function splitTaskLines(value: unknown): string[] {
  if (typeof value !== 'string') return []
  return value
    .split(/\r?\n/)
    .map(line => line.replace(/^\s*[-*+]\s+/, '').trim().replace(/^`|`$/g, '').trim())
    .filter(line => line.length > 0 && !line.startsWith('#'))
}

function extractScopePatterns(value: unknown): string[] {
  const patterns: string[] = []
  for (const line of splitTaskLines(value)) {
    const backticked = [...line.matchAll(/`([^`]+)`/g)].map(match => match[1] ?? '')
    const candidates = backticked.length > 0 ? backticked : line.split(',')
    for (const raw of candidates) {
      const candidate = raw.trim().replaceAll('\\', '/')
      if (!candidate || candidate.includes(' ')) continue
      if (!candidate.includes('/') && !candidate.includes('.') && !candidate.includes('*') && !candidate.includes('?')) continue
      if (!patterns.includes(candidate)) patterns.push(candidate)
    }
  }
  return patterns
}

function globRegex(pattern: string): RegExp {
  let source = pattern.trim().replaceAll('\\', '/')
  if (source.endsWith('/')) source += '**'
  let out = '^'
  let index = 0
  while (index < source.length) {
    if (source.startsWith('**/', index)) {
      out += '(?:.*/)?'
      index += 3
    } else if (source.startsWith('**', index)) {
      out += '.*'
      index += 2
    } else if (source[index] === '*') {
      out += '[^/]*'
      index += 1
    } else if (source[index] === '?') {
      out += '[^/]'
      index += 1
    } else {
      out += (source[index] ?? '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      index += 1
    }
  }
  out += '$'
  return new RegExp(out)
}

function taskPathInScope(path: string, patterns: string[]): boolean {
  if (patterns.length === 0) return true
  return patterns.some(pattern => globRegex(pattern).test(path))
}

function normalizeCheckText(value: string): string {
  return value.replaceAll('`', '').replace(/\s+/g, ' ').trim().toLowerCase()
}

interface ReviewEvidenceState {
  checks: Array<{ id: string; title: string; status: string; required: boolean; commandText: string }>
  verdict: string | null
  failures: string[]
  skippedRequired: string[]
  scopeViolations: string[]
  schemaErrors: string[]
}

function reviewEvidence(evidence: unknown): ReviewEvidenceState | null {
  if (evidence === undefined || evidence === null) return null
  if (isRecord(evidence) && evidence.schemaVersion === 'qa-task-evidence-v1') {
    const checks: ReviewEvidenceState['checks'] = []
    if (Array.isArray(evidence.checks)) {
      for (const entry of evidence.checks) {
        if (!isRecord(entry)) continue
        const command = Array.isArray(entry.command)
          ? entry.command.filter((part): part is string => typeof part === 'string').join(' ')
          : ''
        checks.push({
          id: asString(entry.id, 'check'),
          title: asString(entry.title, asString(entry.id, 'check')),
          status: asString(entry.status, 'skipped'),
          required: asBoolean(entry.required, false),
          commandText: command,
        })
      }
    }
    return {
      checks,
      verdict: asString(evidence.verdict, '').toUpperCase() || null,
      failures: checks.filter(item => item.status === 'failed').map(item => item.id),
      skippedRequired: checks.filter(item => item.required && (item.status === 'skipped' || item.status === 'planned')).map(item => item.id),
      scopeViolations: asStringArray(evidence.scopeViolations),
      schemaErrors: [],
    }
  }
  const summary = analyzeEvidence(evidence)
  return {
    checks: summary.checks.map(item => ({
      id: item.id,
      title: item.title,
      status: item.status,
      required: item.required,
      commandText: '',
    })),
    verdict: summary.verdict,
    failures: summary.failures,
    skippedRequired: summary.skippedRequired,
    scopeViolations: [],
    schemaErrors: summary.schemaErrors,
  }
}

export function reviewTask(input: TaskReviewInput): TaskReviewResult {
  const taskId = asString(input.taskId, 'task')
  const title = asString(input.title, taskId)
  const acceptanceCriteria = splitTaskLines(input.acceptance)
  const requiredChecks = splitTaskLines(input.requiredChecks)
  const writeScope = extractScopePatterns(input.writeScope)
  const changedFiles = splitTaskLines(input.changedFiles).map(path => path.replaceAll('\\', '/').replace(/^\.\//, ''))
  const ignorePatterns = ['.teamrelay/**', '.qa-evidence/**', 'artifacts/qa/**', ...extractScopePatterns(input.scopeIgnore)]
  const relevant = changedFiles.filter(path => !ignorePatterns.some(pattern => globRegex(pattern).test(path)))
  const scopeViolations = writeScope.length === 0
    ? []
    : relevant.filter(path => !taskPathInScope(path, writeScope))
  const evidenceState = reviewEvidence(input.evidence)
  if (evidenceState?.scopeViolations.length) {
    for (const path of evidenceState.scopeViolations) {
      if (!scopeViolations.includes(path)) scopeViolations.push(path)
    }
  }
  const coverage: TaskCheckCoverage[] = requiredChecks.map(required => {
    if (!evidenceState) return { required, matched: false, evidenceId: null, status: 'not_provided' }
    const requested = normalizeCheckText(required)
    const match = evidenceState.checks.find(item => {
      const candidates = [item.id, item.title, item.commandText].map(normalizeCheckText).filter(Boolean)
      return candidates.some(candidate =>
        candidate === requested ||
        (candidate.length > 8 && requested.includes(candidate)) ||
        (requested.length > 8 && candidate.includes(requested)),
      )
    })
    return match
      ? { required, matched: true, evidenceId: match.id, status: match.status }
      : { required, matched: false, evidenceId: null, status: 'not_found' }
  })
  const failures = evidenceState?.failures ?? []
  const skippedRequired = evidenceState?.skippedRequired ?? []
  let verdict: TaskReviewResult['verdict'] = 'PASS'
  if (scopeViolations.length > 0 || failures.length > 0 || evidenceState?.verdict === 'FAIL') {
    verdict = 'FAIL'
  } else if (
    evidenceState === null ||
    evidenceState.verdict === null ||
    evidenceState.verdict === 'CONDITIONAL' ||
    evidenceState.verdict === 'PLANNED' ||
    evidenceState.schemaErrors.length > 0 ||
    skippedRequired.length > 0 ||
    requiredChecks.length === 0 ||
    coverage.some(item => !item.matched || item.status !== 'passed')
  ) {
    verdict = 'CONDITIONAL'
  }
  const notes: string[] = [
    'Changed files were supplied by the caller; this tool does not inspect git or the filesystem.',
    'Evidence is self-reported; a coordinator/CI must independently verify logs and hashes.',
  ]
  if (writeScope.length === 0) notes.push('No write-scope patterns supplied; scope enforcement was skipped.')
  if (requiredChecks.length === 0) notes.push('No required checks supplied; task cannot be auto-verified.')
  if (evidenceState?.schemaErrors.length) {
    notes.push(`Evidence schema errors: ${evidenceState.schemaErrors.join('; ')}`)
  }
  if (acceptanceCriteria.length > 0) notes.push('Acceptance criteria require coordinator sign-off.')
  return {
    taskId,
    title,
    acceptanceCriteria,
    requiredChecks,
    writeScope,
    changedFiles: relevant,
    scopeViolations,
    evidenceVerdict: evidenceState?.verdict ?? null,
    requiredCheckCoverage: coverage,
    failures,
    skippedRequired,
    verdict,
    acceptanceReviewRequired: true,
    selfReported: true,
    notes,
  }
}
