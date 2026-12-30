// The desktop window. It starts the local server with a token only this launch knows, and adds that
// token to the window's own requests. The page itself never sees it.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import path from "node:path";
import { createInterface } from "node:readline";
import { app, BrowserWindow, dialog, session } from "electron";

const ROOT = path.join(import.meta.dirname, "..");
const LAUNCH_HEADER = "X-PHR-Launch";
const START_LIMIT_MS = 120_000; // the first start after an update may convert a large record file
const MOST_ERROR_TEXT = 2000;

let server;
let origin;
let quitting = false;

/** The program to run and where: the bundled server in the built app, or Python in a checkout. */
function serverCommand() {
  if (app.isPackaged) {
    const parts = process.resourcesPath;
    return {
      program: path.join(parts, "phr-server", "phr-server"),
      args: [],
      cwd: parts,
      env: { PHR_DB_PATH: path.join(app.getPath("userData"), "phr.db"), PHR_WEB_DIR: path.join(parts, "dist"), ...process.env },
    };
  }
  return { program: pythonPath(), args: ["-m", "backend.desktop"], cwd: ROOT, env: process.env };
}

function pythonPath() {
  // A git worktree lives in .claude/worktrees/<name> and shares the main checkout's environment.
  const places = [process.env.PHR_PYTHON, path.join(ROOT, ".venv/bin/python"), path.join(ROOT, "../../../.venv/bin/python")];
  const found = places.find((place) => place && existsSync(place));
  if (!found) throw new Error("Python was not found. Follow the setup steps in README.md.");
  return found;
}

/** Start the server and resolve with its port. */
function startServer(token) {
  return new Promise((resolve, reject) => {
    const { program, args, cwd, env } = serverCommand();
    server = spawn(program, args, { cwd, env, stdio: ["pipe", "pipe", "pipe"] });
    let errors = "";
    const timer = setTimeout(() => reject(new Error("The records did not open in time.")), START_LIMIT_MS);
    server.stderr.on("data", (text) => (errors = (errors + text).slice(-MOST_ERROR_TEXT)));
    server.stdin.on("error", () => {}); // it stopped early; the exit below says why
    server.on("error", reject);
    server.on("exit", () => {
      clearTimeout(timer);
      const reason = errors.trim().split("\n").at(-1) || "The app's local server stopped.";
      reject(new Error(reason));
      if (origin && !quitting) fail(reason);
    });
    createInterface({ input: server.stdout }).once("line", (line) => {
      clearTimeout(timer);
      resolve(JSON.parse(line).port);
    });
    server.stdin.write(`${token}\n`); // left open: the server stops when it closes
  });
}

function fail(reason) {
  quitting = true;
  dialog.showErrorBox("Family Health Record could not continue", `${reason}\n\nOpen the app again to retry.`);
  app.exit(1);
}

function openWindow() {
  const window = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 380,
    minHeight: 480,
    title: "Family Health Record",
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false },
  });
  // Health records stay in this window: it opens no others and goes to no other address.
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => {
    if (new URL(event.url).origin !== origin) event.preventDefault();
  });
  window.loadURL(origin);
}

async function start() {
  const token = randomBytes(32).toString("base64url");
  const port = await startServer(token);
  origin = `http://127.0.0.1:${port}`;
  // Nothing is kept between launches, so a profile that was unlocked is locked again next time.
  const pages = session.defaultSession;
  await pages.clearStorageData();
  pages.setPermissionRequestHandler((_page, _permission, answer) => answer(false));
  pages.webRequest.onBeforeRequest((request, answer) => {
    const { protocol, origin: target } = new URL(request.url);
    answer({ cancel: !(target === origin || protocol === "blob:" || protocol === "data:" || protocol === "devtools:") });
  });
  pages.webRequest.onBeforeSendHeaders({ urls: [`${origin}/*`] }, (request, answer) =>
    answer({ requestHeaders: { ...request.requestHeaders, [LAUNCH_HEADER]: token } }),
  );
  openWindow();
}

// Two copies would run two servers over one file.
if (app.requestSingleInstanceLock()) {
  app.on("second-instance", () => {
    const [window] = BrowserWindow.getAllWindows();
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", () => {
    quitting = true;
    server?.stdin.end();
  });
  app.whenReady().then(start).catch((error) => fail(error.message));
} else app.quit();
