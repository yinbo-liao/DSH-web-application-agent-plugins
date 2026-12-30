/**
 * Test-only resolver for real DSH harness packages.
 *
 * Point DSH_PROFILE_NODE_MODULES at a directory whose package.json resolves
 * @deepseek-ai/* (default: the local DSH web profile). Production code
 * still imports bare package names; this only makes them resolvable during the
 * optional real integration test.
 */
import { createRequire, registerHooks } from 'node:module'
import { pathToFileURL } from 'node:url'

const profileRoot = process.env.DSH_PROFILE_NODE_MODULES ?? 'C:/Users/yinbo/.dsh/profiles/web'
const requireFromProfile = createRequire(pathToFileURL(`${profileRoot}/package.json`))

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('@deepseek-ai/')) {
      try {
        return { url: pathToFileURL(requireFromProfile.resolve(specifier)).href, shortCircuit: true }
      } catch {
        // Fall through; a missing package should fail loudly in the integration test.
      }
    }
    return nextResolve(specifier, context)
  },
})
