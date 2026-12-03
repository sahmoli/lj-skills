#!/usr/bin/env node
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));

const VALID_EFFORTS = new Set(["low", "medium", "high", "xhigh", "max", "ultra"]);
const VALID_GROK_EFFORTS = new Set(["low", "medium", "high"]);
const VALID_OPUS_EFFORTS = new Set(["low", "medium", "high"]);

// Low-cost orthogonal OpenCode Go pair ONLY (no Kimi K3/3.1, no DeepSeek V4 Pro)
const DEFAULT_GO_MODELS = [
  "opencode-go/muse-spark-1.3-contributor",
  "opencode-go/deepseek-v4.1-flash",
];

// Blocked expensive OpenCode Go slugs unless --allow-expensive-go is explicitly passed
const EXPENSIVE_GO_PATTERNS = [
  /(^|\/)kimi[-_.]?k?3/i,
  /(^|\/)deepseek[-_.]?v4[-_.]?pro/i,
];

// Refuse to ship obvious credential / secret files to external cloud models
const SECRET_FILENAME_PATTERNS = [
  /^\.env(\..+)?$/i,
  /^auth\.json$/i,
  /^(id_rsa|id_ed25519|id_ecdsa)(\..+)?$/i,
  /\.(pem|key|p12|pfx|kdbx)$/i,
  /(secret|credential|token|apikey|api_key).*\.(json|yaml|yml|toml|ini|txt|env)$/i,
];

const CODEX_CONCISE_SUFFIX =
  "\n\n[Output constraint: Be succinct and to the point. Bullet list only (<=200 words). Lead with the core verdict, key flaws/counterexamples, and critical risks. No preamble or restating the prompt.]";

const OPUS_CONCISE_SUFFIX =
  "\n\n[Output constraint: Read-only verification only — do NOT edit files, run shell commands, or invoke skills/tools unless strictly needed to read the referenced local file. Be succinct and to the point: bullet list only (<=200 words). Lead with the core verdict, concrete flaws/counterexamples, and critical risks. No preamble.]";

const OPENCODE_CONCISE_SUFFIX =
  "\n\n[Output constraint: Read-only verification only — do NOT edit files or run shell commands. Be succinct and to the point: bullet list only (<=200 words). Lead with the core verdict, concrete flaws/counterexamples, and critical risks. No preamble.]";

const MAX_INLINE_ATTACHMENT_BYTES = 140 * 1024;
const MAX_AGY_INLINE_PROMPT_CHARS = 12000;
const AGY_MODEL_CACHE_TTL_MS = 24 * 60 * 60 * 1000;

const USAGE = `Usage:
  node run-multi-check.mjs --prompt <text> [options]
  node run-multi-check.mjs --prompt-file <path> [options]

Default Panel (5-Lineage Frontier + Low-Cost Orthogonal; Opus 5.5 OFF by default):
  Gemini Synthesizer + OpenAI Codex (gpt-6.2-sol · medium) + Grok CLI (grok-4.7)
  + OpenCode Go cheap pair (muse-spark-1.3-contributor, deepseek-v4.1-flash)
  (Pass --include-opus / -IncludeOpus to opt-in Antigravity Claude Opus 5.5 when quota >50%)

Options:
  --prompt, -Prompt <text>              Prompt text to send in parallel to active backends
  --prompt-file, -PromptFile <path>     Path to UTF-8 file containing the prompt
  --file, -File, -AttachFiles <path>    Attach local file(s) for DeepCheck, Opus, Codex & OpenCode Go (repeatable or CSV)
  --timeout, -TimeoutSec <sec>          Timeout in seconds for each backend (default: 300)
  --bot, -BotName <name>                Grok Bot name when --grok-mode bot (default: DeepCheck)
  --grok-mode, -GrokMode <mode>         Grok transport: auto | cli | bot (default: cli; auto enables legacy fallback)
  --grok-effort <effort>    Grok CLI reasoning effort (low, medium, high)
  --grok-model, -GrokModel <model>      Grok CLI model ID (default: grok-4.7)
  --include-opus, -IncludeOpus          Opt-in Antigravity Claude Opus 5.5 (default: OFF to protect Opus quota; auto-cools 24h on quota error)
  --opus-model, -OpusModel <model>      Explicit Antigravity CLI model ID for Claude Opus 5.5 (default: auto-detect via 'agy models')
  --opus-effort, -OpusEffort <tier>     Opus 5.5 effort: low|medium|high (default: medium; auto-high on Astra escalation)
  --skip-opus, -SkipOpus                Skip Antigravity Claude Opus 5.5 (default behavior)
  --codex-model, -CodexModel <model>    Codex model slug (default: gpt-6.2-sol)
  --codex-effort, -CodexEffort <tier>   Codex reasoning effort: low|medium|high|xhigh|max|ultra (default: medium)
  --cwd, -Cwd <dir>                     Project root passed to Codex (-C) and agy (--add-dir) in read-only/plan mode
  --skip-codex, -SkipCodex              Skip Codex (zero ChatGPT quota)
  --skip-grok, -SkipGrok                Skip the Grok lineage
  --go-models, -GoModels <csv>          Override comma-separated OpenCode Go models (default: muse-spark-1.3-contributor,deepseek-v4.1-flash)
  --allow-expensive-go                  Explicitly allow blocked expensive OpenCode Go slugs (kimi-k3*, deepseek-v4-pro)
  --skip-opencode-go, -SkipOpenCodeGo   Skip OpenCode Go orthogonal models
  --web-search, -WebSearch              Enable live web search in Codex (passes top-level --search)
  --use-user-config, -UseUserConfig     Load ~/.codex/config.toml (default: ignored to save quota/skip priority tier)
  --no-concise, -NoConcise              Do not append concise output budget constraint
  --persist-session, -PersistSession    Save Codex check to ~/.codex session history (default: ephemeral)
  -h, --help, -Help                     Show this help and exit`;

function normalizeGoModel(slug) {
  const s = slug.trim();
  if (!s) return "";
  return s.includes("/") ? s : `opencode-go/${s}`;
}

function isSensitiveFilename(filePath) {
  const name = basename(filePath);
  return SECRET_FILENAME_PATTERNS.some((re) => re.test(name));
}

function parseArgs(argv) {
  const opts = {
    prompt: "",
    promptFile: "",
    files: [],
    timeoutSec: 300,
    botName: "DeepCheck",
    grokEffort: "",
    grokMode: "cli",
    grokModel: "grok-4.7",
    opusModel: "",
    opusEffort: "",
    skipOpus: true,
    codexModel: "gpt-6.2-sol",
    codexEffort: "medium",
    cwd: "",
    skipCodex: false,
    goModelsRaw: "",
    allowExpensiveGo: false,
    skipOpenCodeGo: false,
    skipGrok: false,
    webSearch: false,
    useUserConfig: false,
    concise: true,
    persistSession: false,
    help: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${arg}`);
      return argv[++i];
    };

    switch (arg) {
      case "-h":
      case "--help":
      case "-Help":
        opts.help = true;
        break;
      case "--prompt":
      case "-Prompt":
        opts.prompt = next();
        break;
      case "--prompt-file":
      case "-PromptFile":
        opts.promptFile = next();
        break;
      case "--file":
      case "-File":
        opts.files.push(next());
        break;
      case "--attach-files":
      case "-AttachFiles": {
        const val = next();
        for (const item of val.split(",")) {
          const trimmed = item.trim();
          if (trimmed) opts.files.push(trimmed);
        }
        break;
      }
      case "--timeout":
      case "-TimeoutSec": {
        const parsed = Number.parseInt(next(), 10);
        if (!Number.isFinite(parsed) || parsed <= 0) {
          throw new Error("TimeoutSec must be a positive integer.");
        }
        opts.timeoutSec = parsed;
        break;
      }
      case "--bot":
      case "-BotName":
        opts.botName = next();
        break;
      case "--grok-mode":
      case "-GrokMode": {
        const gm = next().trim().toLowerCase();
        if (!["auto", "cli", "bot"].includes(gm)) {
          throw new Error(`Invalid grok mode "${gm}". Allowed: auto, cli, bot`);
        }
        opts.grokMode = gm;
        break;
      }
      case "--grok-model":
      case "-GrokModel":
        opts.grokModel = next().trim();
        break;
      case "--grok-effort":
      case "-GrokEffort": {
        const effort = next().trim().toLowerCase();
        if (!VALID_GROK_EFFORTS.has(effort)) {
          throw new Error(`Invalid grok effort "${effort}". Allowed: ${Array.from(VALID_GROK_EFFORTS).join(", ")}`);
        }
        opts.grokEffort = effort;
        break;
      }
      case "--opus-model":
      case "-OpusModel":
        opts.opusModel = next().trim();
        break;
      case "--opus-effort":
      case "-OpusEffort": {
        const effort = next().trim().toLowerCase();
        if (!VALID_OPUS_EFFORTS.has(effort)) {
          throw new Error(`Invalid opus effort "${effort}". Allowed: ${Array.from(VALID_OPUS_EFFORTS).join(", ")}`);
        }
        opts.opusEffort = effort;
        break;
      }
      case "--include-opus":
      case "-IncludeOpus":
        opts.skipOpus = false;
        break;
      case "--skip-opus":
      case "-SkipOpus":
        opts.skipOpus = true;
        break;
      case "--codex-model":
      case "-CodexModel":
        opts.codexModel = next().trim();
        break;
      case "--codex-effort":
      case "-CodexEffort": {
        const effort = next().trim().toLowerCase();
        if (!VALID_EFFORTS.has(effort)) {
          throw new Error(`Invalid codex effort "${effort}". Allowed: ${Array.from(VALID_EFFORTS).join(", ")}`);
        }
        opts.codexEffort = effort;
        break;
      }
      case "--cwd":
      case "-Cwd":
        opts.cwd = next().trim();
        break;
      case "--skip-codex":
      case "-SkipCodex":
        opts.skipCodex = true;
        break;
      case "--go-models":
      case "-GoModels":
        opts.goModelsRaw = next().trim();
        break;
      case "--allow-expensive-go":
      case "-AllowExpensiveGo":
        opts.allowExpensiveGo = true;
        break;
      case "--deepseek-pro":
      case "-DeepSeekPro":
        console.error("[notice] --deepseek-pro is deprecated and ignored to prevent expensive OpenCode Go spend; keeping deepseek-v4.1-flash.");
        break;
      case "--skip-opencode-go":
      case "-SkipOpenCodeGo":
        opts.skipOpenCodeGo = true;
        break;
      case "--skip-grok":
      case "-SkipGrok":
        opts.skipGrok = true;
        break;
      case "--web-search":
      case "-WebSearch":
        opts.webSearch = true;
        break;
      case "--use-user-config":
      case "-UseUserConfig":
        opts.useUserConfig = true;
        break;
      case "--no-concise":
      case "-NoConcise":
        opts.concise = false;
        break;
      case "--persist-session":
      case "-PersistSession":
        opts.persistSession = true;
        break;
      default:
        throw new Error(`Unknown argument: ${arg}`);
    }
  }
  return opts;
}

function resolveWinExecutableOnPath(name) {
  if (process.platform !== "win32") return "";
  try {
    const res = spawnSync("where.exe", [name], { encoding: "utf8", windowsHide: true, timeout: 4000 });
    if (res.status === 0 && res.stdout) {
      const lines = res.stdout
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter((l) => l && existsSync(l));
      const directExe = lines.find((l) => l.toLowerCase().endsWith(".exe"));
      if (directExe) return directExe;
    }
  } catch {
    // ignore lookup error
  }
  return "";
}

function resolveToolTarget(name, npmRelativeScript) {
  if (process.platform === "win32" && process.env.APPDATA && npmRelativeScript?.length) {
    const candidate = join(process.env.APPDATA, "npm", "node_modules", ...npmRelativeScript);
    if (existsSync(candidate)) {
      return { command: process.execPath, prefixArgs: [candidate], useShell: false };
    }
  }
  const winExe = resolveWinExecutableOnPath(name);
  if (winExe) {
    return { command: winExe, prefixArgs: [], useShell: false };
  }
  return { command: name, prefixArgs: [], useShell: false };
}

function resolveAgyBinary() {
  if (process.env.AGY_BIN && existsSync(process.env.AGY_BIN)) {
    return { command: process.env.AGY_BIN, prefixArgs: [], useShell: false };
  }
  if (process.platform === "win32" && process.env.LOCALAPPDATA) {
    const candidate = join(process.env.LOCALAPPDATA, "agy", "bin", "agy.exe");
    if (existsSync(candidate)) {
      return { command: candidate, prefixArgs: [], useShell: false };
    }
  }
  return resolveToolTarget("agy", null);
}

function resolveGrokCliBinary() {
  if (process.env.GROK_BIN && existsSync(process.env.GROK_BIN)) {
    return { command: process.env.GROK_BIN, prefixArgs: [], useShell: false };
  }
  const homeBin = join(homedir(), ".grok", "bin", process.platform === "win32" ? "grok.exe" : "grok");
  if (existsSync(homeBin)) {
    return { command: homeBin, prefixArgs: [], useShell: false };
  }
  const winExe = resolveWinExecutableOnPath("grok");
  if (winExe) {
    return { command: winExe, prefixArgs: [], useShell: false };
  }
  return null;
}

function getOpusCooldownPath() {
  return join(homedir(), ".cache", "lj-panel", "opus-cooldown.json");
}

function readActiveOpusCooldown() {
  try {
    const p = getOpusCooldownPath();
    if (!existsSync(p)) return null;
    const data = JSON.parse(readFileSync(p, "utf8"));
    if (data && typeof data.untilMs === "number" && Date.now() < data.untilMs) {
      return data;
    }
  } catch {
    // ignore cache error
  }
  return null;
}

function recordOpusCooldown(reason) {
  try {
    const p = getOpusCooldownPath();
    mkdirSync(dirname(p), { recursive: true });
    const untilMs = Date.now() + 24 * 3600 * 1000;
    writeFileSync(
      p,
      JSON.stringify({ recordedAt: new Date().toISOString(), untilMs, until: new Date(untilMs).toISOString(), reason }, null, 2),
      "utf8"
    );
  } catch {
    // ignore cache write error
  }
}

function appendUsageTelemetry(records) {
  try {
    const journalDir = process.env.LJ_TELEMETRY_DIR || "";
    if (!journalDir) return;
    if (!existsSync(journalDir)) return;
    const logPath = join(journalDir, "ai-cli-usage.jsonl");
    const payload = records.map((r) => JSON.stringify(r)).join("\n") + "\n";
    writeFileSync(logPath, payload, { encoding: "utf8", flag: "a" });
  } catch {
    // best-effort telemetry; never fail verification
  }
}

function resolveOpenCodeBinary() {
  if (process.env.OPENCODE_BIN && existsSync(process.env.OPENCODE_BIN)) {
    return { command: process.env.OPENCODE_BIN, prefixArgs: [], useShell: false };
  }
  if (process.platform === "win32") {
    const backupDir = join(homedir(), ".cache", "opencode-cli-backup");
    const pinned = join(backupDir, "opencode-2.0.32-win-x64-baseline.exe");
    if (existsSync(pinned)) {
      return { command: pinned, prefixArgs: [], useShell: false };
    }
    if (existsSync(backupDir)) {
      const candidates = readdirSync(backupDir)
        .filter((f) => f.toLowerCase().includes("baseline") && f.toLowerCase().endsWith(".exe"))
        .sort()
        .reverse();
      if (candidates.length > 0) {
        return { command: join(backupDir, candidates[0]), prefixArgs: [], useShell: false };
      }
    }
    const winExe = resolveWinExecutableOnPath("opencode");
    if (winExe) {
      return { command: winExe, prefixArgs: [], useShell: false };
    }
  }
  return { command: "opencode", prefixArgs: [], useShell: false };
}

function killProcessTree(child) {
  if (!child || !child.pid) return;
  if (process.platform === "win32") {
    try {
      const tk = spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
        timeout: 4000,
      });
      if (tk.status === 0) return;
    } catch {
      // fall through to child.kill()
    }
  }
  try {
    if (process.platform !== "win32") {
      try { process.kill(-child.pid, "SIGKILL"); } catch { /* not group leader */ }
    }
    child.kill("SIGKILL");
  } catch {
    // ignore
  }
}

function runIgnoreOutput(target, args, timeoutMs = 20000) {
  return new Promise((resolvePromise) => {
    const child = spawn(target.command, [...(target.prefixArgs || []), ...args], {
      shell: Boolean(target.useShell),
      stdio: "ignore",
      windowsHide: true,
    });
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      killProcessTree(child);
      resolvePromise(-1);
    }, timeoutMs);

    child.on("error", () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolvePromise(-1);
    });
    child.on("close", (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolvePromise(code ?? 1);
    });
  });
}

function runProcess(target, args, { stdinText = null, timeoutMs = 120000, spawnCwd = "", extraEnv = null } = {}) {
  return new Promise((resolvePromise) => {
    const start = Date.now();
    const useStdinPipe = stdinText !== null;
    const child = spawn(target.command, [...(target.prefixArgs || []), ...args], {
      shell: Boolean(target.useShell),
      stdio: [useStdinPipe ? "pipe" : "ignore", "pipe", "pipe"],
      windowsHide: true,
      ...(spawnCwd ? { cwd: spawnCwd } : {}),
      ...(extraEnv ? { env: { ...process.env, ...extraEnv } } : {}),
    });

    const stdoutChunks = [];
    const stderrChunks = [];
    let settled = false;
    let timedOut = false;

    const finalize = (exitCode) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      const rawStderr = Buffer.concat(stderrChunks).toString("utf8").trim();
      const stderr = timedOut
        ? `${rawStderr}\n[runner] timed out after ${Math.round(timeoutMs / 1000)}s`.trim()
        : rawStderr;
      resolvePromise({
        exitCode: timedOut ? 124 : (exitCode ?? 1),
        elapsedSec: ((Date.now() - start) / 1000).toFixed(2),
        stdout: Buffer.concat(stdoutChunks).toString("utf8").trim(),
        stderr,
        timedOut,
      });
    };

    const timer = timeoutMs > 0
      ? setTimeout(() => {
          if (settled) return;
          timedOut = true;
          killProcessTree(child);
          setTimeout(() => finalize(124), 1200);
        }, timeoutMs)
      : null;

    child.stdout?.on("data", (chunk) => stdoutChunks.push(chunk));
    child.stderr?.on("data", (chunk) => stderrChunks.push(chunk));

    child.on("error", (err) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolvePromise({
        exitCode: 1,
        elapsedSec: ((Date.now() - start) / 1000).toFixed(2),
        stdout: "",
        stderr: err.message,
        timedOut: false,
      });
    });

    child.on("close", (code) => {
      finalize(code ?? 1);
    });

    if (useStdinPipe) {
      child.stdin?.on("error", () => {});
      child.stdin?.end(stdinText, "utf8");
    }
  });
}

function parseOpusModelFromAgyModelsOutput(rawOutput, effort) {
  const lines = rawOutput
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  // Strictly match Claude Opus 5.5 lines so we never silently drift to another model or unintended tier
  const opus55 = lines.filter((l) => /opus/i.test(l) && /5[.\-_ ]?5/i.test(l));
  if (opus55.length === 0) return "";

  const effortRe = new RegExp(`[-_ ]${effort}(?:\\s|$|\\))|\\(${effort}\\)`, "i");
  const preferred =
    opus55.find((l) => effortRe.test(l)) ||
    opus55.find((l) => !/[-_ ](low|medium|high|xhigh|max)(?:\s|$|\))/i.test(l));
  if (!preferred) return "";

  const firstCol = preferred.split(/\t|\s{2,}/)[0].trim().replace(/^[-*•>\s]+/, "");
  if (/^[a-z0-9][a-z0-9._-]*$/i.test(firstCol)) return firstCol;
  return "";
}

async function resolveAgyOpusModel(agyTarget, explicitModel, effort) {
  if (explicitModel) return { model: explicitModel, authError: "" };

  const cacheDir = join(homedir(), ".cache");
  const cachePath = join(cacheDir, "lj-panel-agy-models.json");
  try {
    if (existsSync(cachePath)) {
      const cached = JSON.parse(readFileSync(cachePath, "utf8"));
      if (cached && typeof cached.raw === "string" && Date.now() - (cached.updatedAt || 0) < AGY_MODEL_CACHE_TTL_MS) {
        const picked = parseOpusModelFromAgyModelsOutput(cached.raw, effort);
        if (picked) return { model: picked, authError: "" };
      }
    }
  } catch {
    // ignore corrupt cache
  }

  const probe = await runProcess(agyTarget, ["models"], { timeoutMs: 15000 });
  const combined = `${probe.stdout}\n${probe.stderr}`.trim();
  if (/please sign in|not signed in/i.test(combined)) {
    return {
      model: "",
      authError: "Antigravity CLI (agy) is not signed in. Run 'agy' once in PowerShell to sign in, then Opus 5.5 will run automatically.",
    };
  }
  if (probe.exitCode !== 0 || !probe.stdout) {
    return {
      model: "",
      authError: `Could not list Antigravity models via 'agy models': ${combined || `exit=${probe.exitCode}`}`,
    };
  }

  try {
    mkdirSync(cacheDir, { recursive: true });
    writeFileSync(cachePath, JSON.stringify({ updatedAt: Date.now(), raw: probe.stdout }, null, 2), "utf8");
  } catch {
    // ignore cache write failure
  }

  const picked = parseOpusModelFromAgyModelsOutput(probe.stdout, effort);
  if (!picked) {
    return {
      model: "",
      authError: `No exact Claude Opus 5.5 (${effort}) entry found in 'agy models'. Pass -OpusModel <id> explicitly.`,
    };
  }
  return { model: picked, authError: "" };
}

async function isCdpReady(port) {
  try {
    const res = await fetch(`http://127.0.0.1:${port}/json/list`, {
      signal: AbortSignal.timeout(2000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function ensureGrokBotReady(grokbotTarget) {
  const port = process.env.GROKBOT_CDP_PORT || "9333";
  if (!(await isCdpReady(port))) {
    await runIgnoreOutput(grokbotTarget, ["launch"], 25000);
    await new Promise((r) => setTimeout(r, 2000));
  }

  for (let i = 0; i < 15; i++) {
    const code = await runIgnoreOutput(grokbotTarget, ["bots"], 10000);
    if (code === 0) return true;
    await new Promise((r) => setTimeout(r, 1000));
  }
  return false;
}

function formatSection(label, res, botName, timeoutSec) {
  const lines = [`=== [${label}] exit=${res.exitCode} elapsed=${res.elapsedSec}s ===`];
  if (res.stdout) {
    lines.push(res.stdout);
  } else if (res.stderr) {
    lines.push("[stderr]");
    lines.push(res.stderr);
  } else {
    lines.push("(empty output)");
  }

  if (botName) {
    if (res.exitCode === 2) {
      lines.push(`[notice] ${botName} timed out at ${timeoutSec}s while still working; resume with: grokbot wait ${botName}`);
    } else if (res.exitCode === 3) {
      lines.push(`[notice] ${botName} requires manual approval/input in the Grok Bot desktop app (needs_input).`);
    } else if (res.exitCode !== 0 && res.stderr && res.stdout) {
      lines.push("[grokbot stderr]");
      lines.push(res.stderr);
    }
  } else if (res.exitCode !== 0 && res.stderr && res.stdout) {
    lines.push("[stderr]");
    lines.push(res.stderr);
  }

  return lines.join("\n");
}

function resolveGoModelList(opts) {
  if (opts.skipOpenCodeGo) return [];
  const rawList = opts.goModelsRaw
    ? opts.goModelsRaw.split(",").map(normalizeGoModel).filter(Boolean)
    : [...DEFAULT_GO_MODELS];

  const deduped = [...new Set(rawList)];
  if (opts.allowExpensiveGo) return deduped;

  const allowed = [];
  for (const m of deduped) {
    if (EXPENSIVE_GO_PATTERNS.some((re) => re.test(m))) {
      console.error(`[guardrail] Blocked expensive OpenCode Go model '${m}' (pass --allow-expensive-go to override).`);
      continue;
    }
    allowed.push(m);
  }
  return allowed;
}

function buildInlineAttachmentSuffix(resolvedAttachments, targetName, warningCollector) {
  if (!resolvedAttachments.length) return "";
  let totalBytes = 0;
  const blocks = [];
  for (const f of resolvedAttachments) {
    try {
      const st = statSync(f);
      if (!st.isFile()) continue;
      if (totalBytes + st.size > MAX_INLINE_ATTACHMENT_BYTES) {
        const msg = `Skipped inline ${targetName} attachment (>140 KB budget): ${basename(f)} (use -Cwd for local repo inspection)`;
        console.error(`[warning] ${msg}`);
        warningCollector.push(msg);
        continue;
      }
      const raw = readFileSync(f, "utf8");
      if (raw.includes("\u0000")) {
        const msg = `Skipped binary attachment for ${targetName}: ${basename(f)}`;
        console.error(`[warning] ${msg}`);
        warningCollector.push(msg);
        continue;
      }
      totalBytes += st.size;
      blocks.push(`\n\n--- [Attached File: ${basename(f)}] ---\n${raw}`);
    } catch (err) {
      console.error(`[warning] Could not read attachment for ${targetName} (${f}): ${err.message}`);
    }
  }
  return blocks.join("");
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (err) {
    console.error(err.message);
    console.error(USAGE);
    process.exitCode = 1;
    return;
  }

  if (opts.help) {
    console.log(USAGE);
    process.exitCode = 0;
    return;
  }

  let promptText = opts.prompt;
  if (opts.promptFile) {
    const resolvedPromptFile = resolve(opts.promptFile);
    if (!existsSync(resolvedPromptFile)) {
      console.error(`Prompt file not found: ${resolvedPromptFile}`);
      process.exitCode = 1;
      return;
    }
    promptText = readFileSync(resolvedPromptFile, "utf8");
  }

  if (!promptText || !promptText.trim()) {
    console.error("Provide a non-empty --prompt or --prompt-file.");
    process.exitCode = 1;
    return;
  }

  let resolvedCwd = "";
  if (opts.cwd) {
    resolvedCwd = resolve(opts.cwd);
    if (!existsSync(resolvedCwd) || !statSync(resolvedCwd).isDirectory()) {
      console.error(`Cwd directory not found: ${resolvedCwd}`);
      process.exitCode = 1;
      return;
    }
  }

  const resolvedAttachments = [];
  for (const f of opts.files) {
    const resolved = resolve(f);
    if (!existsSync(resolved)) {
      console.error(`[warning] Attached file not found (skipped): ${resolved}`);
      continue;
    }
    if (!statSync(resolved).isFile()) {
      console.error(`[warning] Attached path is not a regular file (skipped): ${resolved}`);
      continue;
    }
    if (isSensitiveFilename(resolved)) {
      console.error(`[guardrail] Refused to attach sensitive credential/secret file: ${resolved}`);
      continue;
    }
    resolvedAttachments.push(resolved);
  }

  const isAstraEscalation =
    opts.codexModel.toLowerCase().includes("astra") && ["high", "xhigh", "max", "ultra"].includes(opts.codexEffort);

  const resolvedOpusEffort = opts.opusEffort || (isAstraEscalation ? "high" : "medium");
  const resolvedGrokEffort = opts.grokEffort || (isAstraEscalation ? "high" : "medium");

  const goModels = resolveGoModelList(opts);
  const processTimeoutMs = (opts.timeoutSec + 30) * 1000;
  const goTimeoutMs = Math.min(processTimeoutMs, Math.max(95000, opts.timeoutSec * 1000));

  const tempSandboxDir = mkdtempSync(join(tmpdir(), "mc-oc-"));
  const runtimeWarnings = [];
  try {
    const emptyCwd = join(tempSandboxDir, "cwd");
    mkdirSync(emptyCwd, { recursive: true });
    // Never write into __dirname (may be read-only); prefer bundled file if present, else temp file
    const bundledEmptyConfig = join(__dirname, "opencode-empty.json");
    let emptyConfigPath = bundledEmptyConfig;
    if (!existsSync(bundledEmptyConfig)) {
      emptyConfigPath = join(tempSandboxDir, "opencode-empty.json");
      writeFileSync(emptyConfigPath, "{}\n", "utf8");
    }

    const tasks = [];

    // 1. Antigravity Claude Opus 5.5 task (OFF by default; opt-in via --include-opus with 24h auto-cooldown on quota errors)
    const activeCooldown = !opts.skipOpus ? readActiveOpusCooldown() : null;
    if (activeCooldown) {
      opts.skipOpus = true;
      runtimeWarnings.push(`Opus 5.5 auto-skipped (24h quota cooldown active until ${activeCooldown.until}).`);
    }
    if (!opts.skipOpus) {
      const agyTarget = resolveAgyBinary();
      const inlineAttach = buildInlineAttachmentSuffix(resolvedAttachments, "Opus 5.5", runtimeWarnings);
      const baseOpusPrompt = `${promptText.trimEnd()}${inlineAttach}`;
      const opusPrompt = opts.concise ? `${baseOpusPrompt}${OPUS_CONCISE_SUFFIX}` : baseOpusPrompt;
      const opusTask = {
        kind: "opus",
        label: `OPUS 5.5 (${opts.opusModel || `resolving:${resolvedOpusEffort}`})`,
        botName: null,
        promise: null,
      };
      opusTask.promise = (async () => {
        const t0 = Date.now();
        const resolved = await resolveAgyOpusModel(agyTarget, opts.opusModel, resolvedOpusEffort);
        if (resolved.authError || !resolved.model) {
          opusTask.label = `OPUS 5.5 (unresolved:${resolvedOpusEffort})`;
          return {
            exitCode: 1,
            elapsedSec: ((Date.now() - t0) / 1000).toFixed(2),
            stdout: "",
            stderr: resolved.authError || "Failed to resolve Claude Opus 5.5 model ID.",
            timedOut: false,
          };
        }
        opusTask.label = `OPUS 5.5 (${resolved.model})`;
        const modelHasEffortSuffix = /[-_](low|medium|high|xhigh|max)$/i.test(resolved.model);
        const agyArgs = [
          "--model",
          resolved.model,
          ...(modelHasEffortSuffix ? [] : ["--effort", resolvedOpusEffort]),
          "--mode",
          "plan",
          "--disable-slash-commands",
          "--output-format",
          "text",
          "--sandbox",
          "--print-timeout",
          `${opts.timeoutSec}s`,
          ...(resolvedCwd ? ["--add-dir", resolvedCwd] : []),
        ];

        let promptArg = opusPrompt;
        if (opusPrompt.length > MAX_AGY_INLINE_PROMPT_CHARS) {
          const opusPromptFile = join(tempSandboxDir, "opus-prompt.md");
          writeFileSync(opusPromptFile, opusPrompt, "utf8");
          agyArgs.push("--add-dir", tempSandboxDir);
          promptArg = `Read the file "${opusPromptFile}" and follow all verification instructions inside it concisely. Do not edit any files.`;
        }
        agyArgs.push(`-p=${promptArg}`);

        const opusRes = await runProcess(agyTarget, agyArgs, {
          stdinText: null,
          timeoutMs: processTimeoutMs,
          spawnCwd: resolvedCwd || emptyCwd,
        });
        if (opusRes.exitCode !== 0 && /quota|rate.?limit|429|exhausted|capacity|limit.?reached|usage.?limit/i.test(`${opusRes.stderr || ""} ${opusRes.stdout || ""}`)) {
          recordOpusCooldown((opusRes.stderr || opusRes.stdout || "quota exhausted").slice(0, 180));
        }
        return opusRes;
      })();
      tasks.push(opusTask);
    }

    // 2. OpenAI Codex task
    if (!opts.skipCodex) {
      const codexTarget = resolveToolTarget("codex", ["@openai", "codex", "bin", "codex.js"]);
      const codexArgs = [
        ...(opts.webSearch ? ["--search"] : []),
        "exec",
        ...(!opts.useUserConfig ? ["--ignore-user-config"] : []),
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        ...(!opts.persistSession ? ["--ephemeral"] : []),
        ...(resolvedCwd ? ["-C", resolvedCwd] : []),
        ...(opts.codexModel ? ["--model", opts.codexModel] : []),
        ...(opts.codexEffort ? ["-c", `model_reasoning_effort="${opts.codexEffort}"`] : []),
        "-",
      ];
      const inlineAttach = buildInlineAttachmentSuffix(resolvedAttachments, "Codex stdin", runtimeWarnings);
      const baseCodexPrompt = `${promptText.trimEnd()}${inlineAttach}`;
      const codexPrompt = opts.concise ? `${baseCodexPrompt}${CODEX_CONCISE_SUFFIX}` : baseCodexPrompt;
      const codexLabel = `CODEX (${opts.codexModel || "default"} | effort=${opts.codexEffort || "default"} | ${opts.useUserConfig ? "user-cfg" : "lean"}${opts.webSearch ? " | web-search" : ""})`;
      tasks.push({
        kind: "codex",
        label: codexLabel,
        botName: null,
        promise: runProcess(codexTarget, codexArgs, {
          stdinText: codexPrompt,
          timeoutMs: processTimeoutMs,
          spawnCwd: resolvedCwd || emptyCwd,
        }),
      });
    }

    // 3. Grok task: auto prefers headless Grok Build CLI (grok-4.7, zero 9333 dependency), falls back to Grok Bot DeepCheck
    if (!opts.skipGrok) {
      const grokCliTarget = resolveGrokCliBinary();
      if (opts.grokMode === "cli" && !grokCliTarget) {
        tasks.push({
          kind: "grok-cli",
          label: "GROK CLI (missing)",
          botName: null,
          promise: Promise.resolve({
            exitCode: 1,
            elapsedSec: "0.00",
            stdout: "",
            stderr: "Headless grok CLI binary not found (~/.grok/bin/grok.exe) while --grok-mode cli was explicitly requested.",
            timedOut: false,
          }),
        });
      } else if ((opts.grokMode === "cli" || opts.grokMode === "auto") && grokCliTarget) {
        const grokModel = opts.grokModel || "grok-4.7";
        const inlineAttach = buildInlineAttachmentSuffix(resolvedAttachments, "Grok CLI", runtimeWarnings);
        // When attachments are already inlined (or no Cwd is provided) and webSearch is off, run pure single-shot
        // without filesystem tools so Grok never loops searching for files it already received inline.
        const grokUsesInlineOnly = !opts.webSearch && (resolvedAttachments.length > 0 || !resolvedCwd);
        const grokDirectSuffix = grokUsesInlineOnly
          ? "\n\n[Note: All required context is provided inline; do NOT invoke tools—output your complete critique directly.]"
          : "";
        const grokPrompt = opts.concise
          ? `${promptText.trimEnd()}${inlineAttach}${OPUS_CONCISE_SUFFIX}${grokDirectSuffix}`
          : `${promptText.trimEnd()}${inlineAttach}${grokDirectSuffix}`;
        // Never combine local file-read tools AND live web_search in the same auto-approved session (prevents prompt-injection exfiltration!)
        const grokToolArgs = opts.webSearch
          ? [
              "--tools", "web_search",
              "--deny", "Bash",
              "--deny", "Edit",
              "--deny", "Write",
              "--deny", "Read",
              "--deny", "Grep",
              "--deny", "WebFetch",
              "--deny", "MCPTool",
              "--always-approve",
              "--max-turns", "4",
            ]
          : grokUsesInlineOnly
            ? [
                "--disable-web-search",
                "--disallowed-tools", "run_terminal_cmd,search_replace,write,read_file,grep,list_dir,todo_write,task",
                "--max-turns", "3",
              ]
            : [
                "--disable-web-search",
                "--tools", "read_file,grep,list_dir",
                "--deny", "Bash",
                "--deny", "Edit",
                "--deny", "Write",
                "--deny", "WebFetch",
                "--deny", "MCPTool",
                "--always-approve",
                "--max-turns", "5",
              ];
        const grokArgs = [
          "-p",
          "--model",
          grokModel,
          "--reasoning-effort",
          resolvedGrokEffort,
          "--no-memory",
          "--no-subagents",
          ...grokToolArgs,
          "--output-format",
          "plain",
        ];
        tasks.push({
          kind: "grok-cli",
          label: `GROK (${grokModel} | effort=${resolvedGrokEffort}${opts.webSearch ? " | web-search" : ""})`,
          promise: runProcess(grokCliTarget, grokArgs, {
            stdinText: grokPrompt,
            timeoutMs: processTimeoutMs,
            spawnCwd: opts.webSearch || grokUsesInlineOnly ? emptyCwd : resolvedCwd,
          }),
        });
      } else {
        const grokbotTarget = resolveToolTarget("grokbot", ["grokbot-bridge", "dist", "cli.js"]);
        const grokbotArgs = ["ask", opts.botName, "-", "--timeout", String(opts.timeoutSec), "--quiet"];
        for (const f of resolvedAttachments) {
          grokbotArgs.push("--file", f);
        }
        tasks.push({
          kind: "grok-bot",
          label: opts.botName.toUpperCase(),
          botName: opts.botName,
          promise: (async () => {
            const t0 = Date.now();
            const storesReady = await ensureGrokBotReady(grokbotTarget);
            if (!storesReady) {
              return {
                exitCode: 1,
                elapsedSec: ((Date.now() - t0) / 1000).toFixed(2),
                stdout: "",
                stderr: "Grok Bot desktop app not connected/ready on debug port. Restart Grok Bot via Desktop shortcut or use --grok-mode cli.",
                timedOut: false,
              };
            }
            return runProcess(grokbotTarget, grokbotArgs, {
              stdinText: promptText,
              timeoutMs: processTimeoutMs,
            });
          })(),
        });
      }
    }

    // 4. OpenCode Go cheap orthogonal pair (muse-spark-1.3-contributor + deepseek-v4.1-flash ONLY)
    if (goModels.length > 0) {
      const ocTarget = resolveOpenCodeBinary();
      const ocPrompt = opts.concise ? `${promptText.trimEnd()}${OPENCODE_CONCISE_SUFFIX}` : promptText;
      const sharedPromptFile = join(tempSandboxDir, "prompt.md");
      writeFileSync(sharedPromptFile, ocPrompt, "utf8");

      for (let idx = 0; idx < goModels.length; idx++) {
        const modelSlug = goModels[idx];
        const perModelCwd = join(tempSandboxDir, `cwd-${idx}`);
        mkdirSync(perModelCwd, { recursive: true });
        const ocArgs = ["run", "--standalone", "--auto", "-m", modelSlug];
        for (const f of resolvedAttachments) {
          ocArgs.push("--file", f);
        }
        ocArgs.push("--file", sharedPromptFile);
        ocArgs.push("Follow all verification instructions in the attached prompt.md concisely.");
        const shortName = modelSlug.replace(/^opencode-go\//, "");
        const runGoOnce = () =>
          runProcess(ocTarget, ocArgs, {
            stdinText: null,
            timeoutMs: goTimeoutMs,
            spawnCwd: perModelCwd,
            extraEnv: {
              OPENCODE_CONFIG: emptyConfigPath,
              PWD: perModelCwd,
              PYTHONUTF8: "1",
            },
          });
        const runGoWithRetry = async () => {
          if (idx > 0) {
            await new Promise((r) => setTimeout(r, idx * 450));
          }
          let res = await runGoOnce();
          for (let attempt = 0; attempt < 2; attempt++) {
            if (res.exitCode !== 0 && /Standalone server exited|SQLITE_BUSY|database is locked/i.test(res.stderr || "")) {
              await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
              res = await runGoOnce();
            } else {
              break;
            }
          }
          return res;
        };
        tasks.push({
          kind: "opencode-go",
          label: `OPENCODE-GO (${shortName})`,
          botName: null,
          promise: runGoWithRetry(),
        });
      }
    }

    if (tasks.length === 0) {
      console.error("All backends were skipped; nothing to run.");
      process.exitCode = 1;
      return;
    }

    const results = await Promise.all(tasks.map((t) => t.promise));

    const outBlocks = [];
    const summaryItems = [];
    if (opts.skipOpus) {
      outBlocks.push("=== [OPUS 5.5] skipped (--skip-opus) ===");
      summaryItems.push("Opus 5.5: skipped");
    }
    if (opts.skipCodex) {
      outBlocks.push("=== [CODEX] skipped (--skip-codex) ===");
      summaryItems.push("Codex: skipped");
    }
    if (opts.skipGrok) {
      const label = opts.grokMode === "bot" ? opts.botName : "Grok CLI";
      outBlocks.push(`=== [${label.toUpperCase()}] skipped (--skip-grok) ===`);
      summaryItems.push(`${label}: skipped`);
    }
    if (opts.skipOpenCodeGo) {
      outBlocks.push("=== [OPENCODE-GO] skipped (--skip-opencode-go) ===");
      summaryItems.push("OpenCode-Go: skipped");
    }

    let okCount = 0;
    let failCount = 0;
    const telemetryRecords = [];
    const nowIso = new Date().toISOString();
    const todayStr = nowIso.slice(0, 10);
    for (let i = 0; i < tasks.length; i++) {
      const t = tasks[i];
      const r = results[i];
      const ok = r.exitCode === 0 && Boolean(r.stdout);
      if (ok) {
        okCount++;
        summaryItems.push(`${t.label}: OK (${r.elapsedSec}s)`);
      } else {
        failCount++;
        summaryItems.push(`${t.label}: FAIL(exit=${r.exitCode})`);
      }
      telemetryRecords.push({
        date: todayStr,
        ts: nowIso,
        caller: "lj-panel",
        provider: t.kind,
        model: t.label,
        elapsed_sec: Number(r.elapsedSec) || 0,
        exit_code: r.exitCode,
        ok,
      });
      outBlocks.push(formatSection(t.label, r, t.botName, opts.timeoutSec));
    }
    appendUsageTelemetry(telemetryRecords);

    const summaryLines = [`=== [PANEL SUMMARY] ok=${okCount} fail=${failCount} ===`, ...summaryItems.map((s) => `- ${s}`)];
    if (runtimeWarnings.length > 0) {
      summaryLines.push(...runtimeWarnings.map((w) => `- [warn] ${w}`));
    }
    outBlocks.push(summaryLines.join("\n"));

    console.log(outBlocks.join("\n\n"));
    process.exitCode = okCount > 0 ? 0 : 1;
  } finally {
    try {
      rmSync(tempSandboxDir, { recursive: true, force: true });
    } catch {
      // ignore temp cleanup failure
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
