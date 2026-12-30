/**
 * Minimal stand-in for `@deepseek-ai/cordis` used only by plugin tests.
 * Supports the surface this plugin uses: service provision/resolution, plugin
 * composition, `ctx.inject` for optional services, fibers and disposal.
 */

class ContextImpl {
  constructor() {
    this._services = new Map()
    this._listeners = new Map()
    this._disposers = []
    this._frames = []
    this._pendingInjects = []
    this._disposed = false
    this.logs = []
    this.logger = {
      warn: (message) => this.logs.push(message),
      info: (message) => this.logs.push(message),
      error: (message) => this.logs.push(message),
    }
    this.fiber = { dispose: () => this.dispose() }
    return new Proxy(this, {
      get(target, property, receiver) {
        if (property in target) return Reflect.get(target, property, receiver)
        return target._services.get(property)
      },
      set(target, property, value, receiver) {
        return Reflect.set(target, property, value, receiver)
      },
    })
  }

  addDisposer(disposer) {
    const frame = this._frames[this._frames.length - 1]
    if (frame === undefined) this._disposers.push(disposer)
    else frame.push(disposer)
    return disposer
  }

  provide(name, value) {
    if (this._services.has(name)) throw new Error(`service "${name}" is already provided`)
    this._services.set(name, value)
    this.addDisposer(() => {
      if (this._services.get(name) === value) this._services.delete(name)
    })
    this._flushInjects()
    return value
  }

  get(name) {
    return this._services.get(name)
  }

  set(name, value) {
    if (!this._services.has(name)) throw new Error(`service "${name}" is not provided`)
    this._services.set(name, value)
    return value
  }

  /**
   * Cordis waits for the listed services before running the callback. The stub
   * runs it immediately when all are present, or when they are provided later.
   */
  inject(deps, callback) {
    const entry = { deps: [...deps], callback, done: false }
    this._pendingInjects.push(entry)
    this._flushInjects()
    return this.addDisposer(() => {
      const index = this._pendingInjects.indexOf(entry)
      if (index >= 0) this._pendingInjects.splice(index, 1)
    })
  }

  _flushInjects() {
    for (const entry of this._pendingInjects) {
      if (entry.done) continue
      if (entry.deps.every(dep => this._services.has(dep))) {
        entry.done = true
        entry.callback(this)
      }
    }
  }

  on(event, listener) {
    const listeners = this._listeners.get(event) ?? []
    listeners.push(listener)
    this._listeners.set(event, listeners)
    return this.addDisposer(() => {
      const current = this._listeners.get(event)
      if (current === undefined) return
      const index = current.indexOf(listener)
      if (index >= 0) current.splice(index, 1)
    })
  }

  listeners(event) {
    return [...(this._listeners.get(event) ?? [])]
  }

  emit(event, ...args) {
    for (const listener of this.listeners(event)) listener(...args)
  }

  async plugin(plugin, config) {
    const definition = plugin?.default ?? plugin
    const frame = []
    this._frames.push(frame)
    try {
      if (typeof definition === 'function') {
        await definition(this, config)
      } else if (definition !== null && typeof definition === 'object' && typeof definition.apply === 'function') {
        await definition.apply(this, config)
      } else {
        throw new Error('invalid plugin: expected a function or an object with apply()')
      }
    } finally {
      this._frames.pop()
    }
    return {
      dispose: () => {
        for (const disposer of frame.reverse()) disposer()
      },
    }
  }

  dispose() {
    if (this._disposed) return
    this._disposed = true
    for (const disposer of this._disposers.reverse()) disposer()
    this._disposers = []
    this._listeners.clear()
    this._services.clear()
    this._pendingInjects = []
  }
}

export class Context extends ContextImpl {}
