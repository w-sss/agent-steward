/**
 * Host half: 每轮结束后，把最近改动过的会话登记进 steward 的扫描历史。
 *
 * 只做三件事：节流、找到能用的 python、拉起 `python -m steward autoregister --quiet`。
 * 失败一律吞掉——登记是旁路，不能影响会话本身；诊断信息写到 <state>/plugin.log。
 */

import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const DEFAULTS = {
  projectDir: '',
  python: 'python',
  windowSeconds: 7200,
  debounceSeconds: 20,
}

let lastRunAt = 0
let running = false

function stateDir() {
  return process.env.STEWARD_STATE_DIR || path.join(os.homedir(), '.steward')
}

function log(message) {
  try {
    const dir = stateDir()
    fs.mkdirSync(dir, { recursive: true })
    fs.appendFileSync(
      path.join(dir, 'plugin.log'),
      `${new Date().toISOString()} ${message}\n`,
      'utf8',
    )
  } catch {
    // 日志写不进去也不影响登记。
  }
}

function dshRuntimePythons() {
  const found = []
  try {
    const root = path.join(os.homedir(), '.dsh', 'dsh-runtimes')
    for (const name of fs.readdirSync(root)) {
      const candidate = path.join(root, name, 'dependencies', 'python', 'python.exe')
      if (candidate && fs.existsSync(candidate)) found.push(candidate)
    }
  } catch {
    // 没有这个目录就算了。
  }
  return found
}

function pythonCandidates(config) {
  const list = [config.python, process.env.STEWARD_PYTHON, 'python', 'py']
  return [...new Set(list.filter((item) => item && String(item).trim()))].concat(dshRuntimePythons())
}

function resolveProjectDir(config) {
  return config.projectDir || process.env.STEWARD_HOME || ''
}

function runOnce(config) {
  const projectDir = resolveProjectDir(config)
  const args = ['-X', 'utf8', '-m', 'steward', 'autoregister', '--quiet']
  const window = Number(config.windowSeconds || DEFAULTS.windowSeconds)
  if (Number.isFinite(window) && window > 0) {
    args.push('--window', String(Math.round(window)))
  }
  const candidates = pythonCandidates(config)

  const attempt = (index) => {
    if (index >= candidates.length) {
      running = false
      log('spawn failed: no usable python')
      return
    }
    const command = candidates[index]
    let child
    try {
      child = spawn(command, args, {
        cwd: projectDir || undefined,
        stdio: 'ignore',
        windowsHide: true,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
          PYTHONPATH: projectDir || process.env.PYTHONPATH || '',
        },
      })
    } catch (error) {
      log(`spawn threw ${command}: ${error?.message || error}`)
      attempt(index + 1)
      return
    }
    child.on('error', (error) => {
      log(`spawn error ${command}: ${error?.code || error?.message || error}`)
      attempt(index + 1)
    })
    child.on('exit', (code) => {
      running = false
      log(`exit ${command} code=${code}`)
    })
  }

  attempt(0)
}

function trigger(config) {
  const now = Date.now()
  if (running) {
    log('skip: previous run still active')
    return
  }
  if (now - lastRunAt < (config.debounceSeconds || DEFAULTS.debounceSeconds) * 1000) return
  lastRunAt = now
  running = true
  log('trigger autoregister')
  runOnce(config)
}

export function apply(ctx, config = {}) {
  const merged = { ...DEFAULTS, ...config }
  let lastSession = '-'
  ctx.on('session/event', (session, event) => {
    if (!event || event.type !== 'turn/end') return
    try {
      lastSession = session?.header?.id || lastSession
      log(`turn/end session=${lastSession}`)
      trigger(merged)
    } catch (error) {
      log(`handler threw: ${error?.message || error}`)
    }
  })
  log(`plugin applied (projectDir=${merged.projectDir || '-'})`)
}
