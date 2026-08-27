# Personal AI

A fully local AI chat app. FastAPI backend talks to Ollama on your machine,
React frontend gives you a clean chat UI. Nothing ever leaves your laptop —
no API keys, no cloud calls, no telemetry.

## Prerequisites

1. **Ollama installed and running** — https://ollama.com/download
2. **A chat model pulled**, e.g.:
   ```
   ollama pull qwen2.5:7b
   ```
3. **An embedding model pulled** (needed for the document/PDF feature):
   ```
   ollama pull nomic-embed-text
   ```
4. **Python 3.10+** and **Node.js 18+** installed on your laptop.

## Project structure

```
personal-ai/
├── backend/
│   ├── main.py           # FastAPI app
│   └── requirements.txt
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── main.jsx
        ├── App.jsx
        └── App.css
```

## Running it (web version, for development/testing)

### 1. Start the backend

Open a terminal in the `backend/` folder:

```bash
cd backend
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Mac/Linux
pip install -r requirements.txt
python main.py
```

This starts the API at `http://localhost:8000`. A `personal_ai.db` SQLite
file will appear here automatically — that's your local chat history.

### 2. Start the frontend

Open a **second** terminal in the `frontend/` folder:

```bash
cd frontend
npm install
npm run dev
```

This starts the UI at `http://localhost:5173`. Open that in your browser.

### 3. Check the status LED

In the sidebar, bottom-left: an amber pulsing dot means the backend can
reach Ollama. Red means Ollama isn't running — start it (or run
`ollama serve` manually) and refresh.

## How it works

- **`/chat`** (POST) — streams the model's reply back token-by-token using
  Ollama's `/api/chat` streaming endpoint, and saves both your message and
  the reply to SQLite.
- **`/conversations`** — list, create, and delete saved chats, so history
  persists across restarts.
- **`/models`** — lists whichever models you've pulled in Ollama, so the
  dropdown in the UI always matches what's actually installed.

## Using documents (PDF/DOCX/TXT/MD/CSV)

Click **+ Add** under "Documents" in the sidebar and pick a file. Behind
the scenes:

1. Text is extracted from the file (`pypdf` for PDFs, `python-docx` for
   Word docs).
2. The text is split into ~250-word overlapping chunks.
3. Each chunk is turned into a vector with Ollama's `nomic-embed-text`
   model and stored in `personal_ai.db` — no cloud embedding APIs.
4. When you ask a question, your query is embedded the same way, compared
   against all stored chunks with cosine similarity, and the most relevant
   ones are quietly added as context before the model answers. The
   response will show "Sourced from: ..." if it used your documents.

Delete a document with the × next to it — this removes its chunks and the
underlying file from `uploads/`.

## Running it as a real desktop app (Electron)

This gives you a native app window — no browser tabs, no address bar —
that starts the backend automatically and shows up as its own window you
can pin to your taskbar.

**One-time setup:**

1. Make sure `backend/venv` already exists and has everything installed
   (follow the web-version steps above at least once).

2. Build the frontend into static files Electron can load:
   ```bash
   cd frontend
   npm run build
   ```
   This creates a `frontend/dist/` folder. Re-run this any time you change
   the frontend code — Electron loads the built files, not the dev server.

3. Install Electron:
   ```bash
   cd electron
   npm install
   ```

**Test it:**
```bash
cd electron
npm start
```
A window should open with the chat UI — no browser chrome at all. It
automatically started the backend for you; check the sidebar's status LED
to confirm it connected to Ollama.

**Make it launchable from your desktop (no terminal needed going forward):**

1. In File Explorer, go to `electron/node_modules/electron/dist/`
2. Find `electron.exe`
3. Right-click it → **Send to → Desktop (create shortcut)**
4. On the desktop, right-click the new shortcut → **Properties**
5. In the **"Target"** field, add a space and `.` at the very end, so it
   reads like: `...\electron.exe" .`
6. In the **"Start in"** field, set it to your `electron` folder path, e.g.
   `C:\Users\ADITYA\personal-ai\personal-ai\electron`
7. Optionally rename the shortcut to "Personal AI" and change its icon
   under **Properties → Change Icon**
8. Click OK — now double-clicking this shortcut opens your app directly,
   and you can pin it to the taskbar or Start menu like any other app.

## Next steps to extend it

- **System prompt / personality**: add a `system` message at the start of
  the `messages` list in `main.py`'s `chat()` function.
- **Voice input**: wire up Whisper.cpp for fully offline speech-to-text.
- **Image understanding**: swap in a multimodal model like `llava` or
  `qwen2.5vl` and send images as part of the Ollama payload.