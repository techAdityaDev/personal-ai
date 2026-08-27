/**
 * Electron main process for Personal AI.
 *
 * On launch: starts the FastAPI backend (using the venv you already set up
 * in backend/) as a background process, then opens a native app window
 * loading the built React frontend. Closing the window stops the backend.
 */

const { app, BrowserWindow } = require("electron");
const path = require("path");
const { spawn } = require("child_process");

let backendProcess;
let mainWindow;

function startBackend() {
  const backendDir = path.join(__dirname, "..", "backend");
  const pythonExe = path.join(backendDir, "venv", "Scripts", "python.exe");

  backendProcess = spawn(pythonExe, ["main.py"], {
    cwd: backendDir,
    windowsHide: true,
  });

  backendProcess.stdout.on("data", (data) => {
    console.log(`[backend] ${data}`);
  });
  backendProcess.stderr.on("data", (data) => {
    console.error(`[backend] ${data}`);
  });
  backendProcess.on("error", (err) => {
    console.error("Failed to start backend:", err);
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 780,
    minHeight: 560,
    autoHideMenuBar: true,
    backgroundColor: "#12151a",
    icon: path.join(__dirname, "icon.png"),
    webPreferences: {
      contextIsolation: true,
    },
  });

  const indexPath = path.join(__dirname, "..", "frontend", "dist", "index.html");
  mainWindow.loadFile(indexPath);
}

app.whenReady().then(() => {
  startBackend();
  // Give the backend a moment to boot. The UI itself also polls /health
  // and shows the connection status, so this doesn't need to be exact.
  setTimeout(createWindow, 1200);

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (backendProcess) backendProcess.kill();
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  if (backendProcess) backendProcess.kill();
});