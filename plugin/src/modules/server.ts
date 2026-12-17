/**
 * server.ts — starts the Python backend (server/) from inside Zotero, so no terminal is needed.
 *
 * ensureServer() first asks GET /health. If something already answers (a server started by hand,
 * e.g. with --reload, or one left over from a crashed Zotero), it is reused. Otherwise it runs
 *   <serverDir>/.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port <port>
 * creating .venv with `uv sync` on a machine's first run, and waits until /health answers.
 * stopServer() stops only a process this file started. macOS and Linux (Firefox's Subprocess
 * module, Unix paths); Windows is not supported.
 */

const SUBPROCESS_URL = "resource://gre/modules/Subprocess.sys.mjs";
const STARTUP_TIMEOUT_MS = 60_000; // imports take ~5 s; the margin is for slow disks
const HEALTH_TIMEOUT_MS = 1_500;
const OUTPUT_LINES_KEPT = 30; // shown in the error notice if the server fails to start

// Zotero opened from the Dock or a desktop launcher doesn't inherit the shell's PATH, so `uv`
// usually isn't found by name. These are its installer / package-manager defaults on macOS and Linux.
const UV_DIRS = [
  "~/.local/bin",
  "~/.cargo/bin",
  "/opt/homebrew/bin",
  "/usr/local/bin",
  "/home/linuxbrew/.linuxbrew/bin",
  "/usr/bin",
];

export interface ServerOptions {
  url: string; // e.g. http://127.0.0.1:8765
  autoStart: boolean;
  serverDir: string; // folder containing app.py; "" = the one this plugin was built next to
  onStarting?: (message: string) => void;
}

let starting: Promise<boolean> | null = null;
let child: any = null; // the process we started; never one we only found running
const recentOutput: string[] = [];

const Z = (): any => Zotero;

/** True once a server answers /health; false if none is running and auto-start is off. Throws if starting fails. */
export async function ensureServer(options: ServerOptions): Promise<boolean> {
  if (await isHealthy(options.url)) return true;
  if (!options.autoStart) return false;
  // One start at a time: a request made while the server is booting waits for the same attempt.
  starting ??= start(options).finally(() => (starting = null));
  return starting;
}

export function stopServer(): void {
  // SIGTERM, then SIGKILL after 1 s if uvicorn hasn't exited.
  child?.kill(1000);
  child = null;
}

async function start(options: ServerOptions): Promise<boolean> {
  const dir = (options.serverDir || __defaultServerDir__).replace(/\/+$/, "");
  if (!exists(`${dir}/app.py`)) {
    throw new Error(`Server folder not found: ${dir}. Set it in Settings → Paper Highlighter.`);
  }
  const { Subprocess } = ChromeUtils.importESModule(SUBPROCESS_URL) as any;

  const python = `${dir}/.venv/bin/python`;
  if (!exists(python)) {
    // First run on this machine: build server/.venv from pyproject.toml + uv.lock.
    const uv = findUv();
    if (!uv) throw new Error("uv not found. Install it (docs.astral.sh/uv) or start the server by hand.");
    options.onStarting?.("Installing the backend's Python packages (first run only)…");
    const sync = await Subprocess.call({ command: uv, arguments: ["sync"], workdir: dir, stderr: "stdout" });
    void collectOutput(sync, "uv sync");
    const { exitCode } = await sync.wait();
    if (exitCode !== 0) throw new Error(`uv sync failed (exit ${exitCode}):\n${lastOutput()}`);
  }

  options.onStarting?.("Starting the highlighter backend…");
  const port = new URL(options.url).port || "80";
  child = await Subprocess.call({
    command: python,
    arguments: ["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", port],
    workdir: dir, // app.py imports pipeline.py, scoring.py and pdf_parsing/ relative to this folder
    environment: { PYTHONUNBUFFERED: "1" }, // so log lines arrive as they happen
    environmentAppend: true,
    stderr: "stdout",
  });
  void collectOutput(child, "server");

  const deadline = Date.now() + STARTUP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (await isHealthy(options.url)) return true;
    // Exited early: usually the port is taken by another program, or an import error.
    if (child?.exitCode != null) {
      const code = child.exitCode;
      child = null;
      throw new Error(`The backend stopped during startup (exit ${code}):\n${lastOutput()}`);
    }
    await Z().Promise.delay(500);
  }
  stopServer();
  throw new Error(`The backend didn't answer within ${STARTUP_TIMEOUT_MS / 1000} s:\n${lastOutput()}`);
}

async function isHealthy(url: string): Promise<boolean> {
  try {
    await Z().HTTP.request("GET", `${url}/health`, { timeout: HEALTH_TIMEOUT_MS });
    return true;
  } catch {
    return false;
  }
}

// Forwards the process's output to Zotero's debug log (Help → Debug Output Logging)
// and keeps the last lines for error notices.
async function collectOutput(proc: any, label: string): Promise<void> {
  try {
    let chunk: string;
    while ((chunk = await proc.stdout.readString())) {
      for (const line of chunk.split("\n").filter((l) => l.trim())) {
        Z().debug(`[paper-highlighter ${label}] ${line}`);
        recentOutput.push(line);
        if (recentOutput.length > OUTPUT_LINES_KEPT) recentOutput.shift();
      }
    }
  } catch {
    // the pipe closes when the process exits
  }
}

function lastOutput(): string {
  return recentOutput.slice(-8).join("\n");
}

function findUv(): string | null {
  const env = (Services as any).env;
  const home: string = env.get("HOME");
  const pathDirs: string[] = (env.get("PATH") || "").split(":");
  for (const dir of [...pathDirs, ...UV_DIRS.map((d) => d.replace("~", home))]) {
    if (dir && exists(`${dir}/uv`)) return `${dir}/uv`;
  }
  return null;
}

function exists(path: string): boolean {
  try {
    return Z().File.pathToFile(path).exists();
  } catch {
    return false;
  }
}
