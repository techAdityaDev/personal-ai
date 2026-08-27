"""
Personal AI - FastAPI backend
Talks to a local Ollama server (http://localhost:11434) and streams responses.
Stores chat history AND uploaded document chunks in a local SQLite file
(personal_ai.db) - nothing leaves your machine, including embeddings.
"""

import json
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Optional

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

OLLAMA_URL = "http://localhost:11434"
DB_PATH = "personal_ai.db"
UPLOAD_DIR = "uploads"
EMBED_MODEL = "nomic-embed-text"

os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="Personal AI Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # local-only app, no public exposure — safe to be permissive
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Database setup ----------

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations (id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                filepath TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS document_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                embedding TEXT NOT NULL,
                FOREIGN KEY (document_id) REFERENCES documents (id)
            )
        """)


init_db()


# ---------- Schemas ----------

class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[int] = None
    model: str = "qwen2.5:7b"
    use_documents: bool = True


class NewConversationRequest(BaseModel):
    title: str = "New chat"


# ---------- Conversation helpers ----------

def create_conversation(title: str) -> int:
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO conversations (title, created_at) VALUES (?, ?)",
            (title, time.time()),
        )
        return cur.lastrowid


def save_message(conversation_id: int, role: str, content: str):
    with get_db() as db:
        db.execute(
            "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (conversation_id, role, content, time.time()),
        )


def get_conversation_history(conversation_id: int) -> list[dict]:
    with get_db() as db:
        rows = db.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id ASC",
            (conversation_id,),
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]


# ---------- Document text extraction ----------

def extract_text(filepath: str, filename: str) -> str:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""

    if ext == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(filepath)
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)

    if ext in ("docx",):
        import docx
        doc = docx.Document(filepath)
        return "\n\n".join(p.text for p in doc.paragraphs)

    if ext in ("txt", "md", "csv"):
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()

    raise ValueError(f"Unsupported file type: .{ext}")


def chunk_text(text: str, chunk_words: int = 250, overlap_words: int = 40) -> list[str]:
    words = text.split()
    if not words:
        return []
    chunks = []
    step = max(chunk_words - overlap_words, 1)
    for start in range(0, len(words), step):
        chunk = " ".join(words[start:start + chunk_words])
        if chunk.strip():
            chunks.append(chunk)
        if start + chunk_words >= len(words):
            break
    return chunks


# ---------- Embeddings ----------

async def embed_text(text: str) -> list[float]:
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={"model": EMBED_MODEL, "prompt": text},
        )
        resp.raise_for_status()
        return resp.json()["embedding"]


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = (np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


async def retrieve_relevant_chunks(query: str, top_k: int = 4, min_score: float = 0.3):
    """Embed the query and return the most relevant stored document chunks."""
    with get_db() as db:
        rows = db.execute("""
            SELECT dc.content, dc.embedding, d.filename
            FROM document_chunks dc
            JOIN documents d ON d.id = dc.document_id
        """).fetchall()

    if not rows:
        return []

    query_embedding = np.array(await embed_text(query))

    scored = []
    for row in rows:
        chunk_embedding = np.array(json.loads(row["embedding"]))
        score = cosine_similarity(query_embedding, chunk_embedding)
        if score >= min_score:
            scored.append((score, row["filename"], row["content"]))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


# ---------- Routes: health / models ----------

@app.get("/health")
async def health():
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{OLLAMA_URL}/api/tags")
            resp.raise_for_status()
        return {"backend": "ok", "ollama": "ok"}
    except Exception as e:
        return {"backend": "ok", "ollama": "unreachable", "error": str(e)}


@app.get("/models")
async def list_models():
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{OLLAMA_URL}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        return {"models": [m["name"] for m in data.get("models", [])]}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Could not reach Ollama: {e}")


# ---------- Routes: conversations ----------

@app.get("/conversations")
async def list_conversations():
    with get_db() as db:
        rows = db.execute(
            "SELECT id, title, created_at FROM conversations ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/conversations")
async def new_conversation(req: NewConversationRequest):
    conv_id = create_conversation(req.title)
    return {"id": conv_id, "title": req.title}


@app.get("/conversations/{conversation_id}/messages")
async def get_messages(conversation_id: int):
    return get_conversation_history(conversation_id)


@app.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: int):
    with get_db() as db:
        db.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
        db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return {"deleted": conversation_id}


# ---------- Routes: documents ----------

@app.get("/documents")
async def list_documents():
    with get_db() as db:
        rows = db.execute("""
            SELECT d.id, d.filename, d.created_at, COUNT(dc.id) as chunk_count
            FROM documents d
            LEFT JOIN document_chunks dc ON dc.document_id = d.id
            GROUP BY d.id
            ORDER BY d.created_at DESC
        """).fetchall()
        return [dict(r) for r in rows]


@app.post("/documents")
async def upload_document(file: UploadFile = File(...)):
    ext = file.filename.lower().rsplit(".", 1)[-1] if "." in file.filename else ""
    if ext not in ("pdf", "docx", "txt", "md", "csv"):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type .{ext}. Use PDF, DOCX, TXT, MD, or CSV.",
        )

    saved_name = f"{uuid.uuid4().hex}_{file.filename}"
    filepath = os.path.join(UPLOAD_DIR, saved_name)
    with open(filepath, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        text = extract_text(filepath, file.filename)
    except Exception as e:
        os.remove(filepath)
        raise HTTPException(status_code=422, detail=f"Could not read file: {e}")

    chunks = chunk_text(text)
    if not chunks:
        os.remove(filepath)
        raise HTTPException(status_code=422, detail="No extractable text found in file.")

    with get_db() as db:
        cur = db.execute(
            "INSERT INTO documents (filename, filepath, created_at) VALUES (?, ?, ?)",
            (file.filename, filepath, time.time()),
        )
        document_id = cur.lastrowid

    try:
        for i, chunk in enumerate(chunks):
            embedding = await embed_text(chunk)
            with get_db() as db:
                db.execute(
                    "INSERT INTO document_chunks (document_id, chunk_index, content, embedding) VALUES (?, ?, ?, ?)",
                    (document_id, i, chunk, json.dumps(embedding)),
                )
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Embedding failed: {e}. Make sure you've run "
                f"'ollama pull {EMBED_MODEL}' first."
            ),
        )

    return {"id": document_id, "filename": file.filename, "chunks": len(chunks)}


@app.delete("/documents/{document_id}")
async def delete_document(document_id: int):
    with get_db() as db:
        row = db.execute("SELECT filepath FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row and os.path.exists(row["filepath"]):
            os.remove(row["filepath"])
        db.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
        db.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    return {"deleted": document_id}


# ---------- Routes: chat ----------

@app.post("/chat")
async def chat(req: ChatRequest):
    """
    Streams a response token-by-token from Ollama back to the client.
    If relevant document chunks are found for the query, they're injected
    as a system message (not saved to history) so the model can use them.
    """
    conversation_id = req.conversation_id
    if conversation_id is None:
        title = req.message[:40] + ("..." if len(req.message) > 40 else "")
        conversation_id = create_conversation(title)

    history = get_conversation_history(conversation_id)
    history.append({"role": "user", "content": req.message})
    save_message(conversation_id, "user", req.message)

    messages_to_send = list(history)
    sources_used = []

    if req.use_documents:
        try:
            relevant = await retrieve_relevant_chunks(req.message)
        except Exception:
            relevant = []  # embedding model probably not pulled - fail quietly

        if relevant:
            context_block = "\n\n---\n\n".join(
                f"[From {fname}]\n{content}" for _, fname, content in relevant
            )
            sources_used = sorted(set(fname for _, fname, _ in relevant))
            messages_to_send = [
                {
                    "role": "system",
                    "content": (
                        "The user has shared documents. Use the following excerpts "
                        "if they're relevant to the question, and mention which "
                        "document you drew from. Ignore them if not relevant.\n\n"
                        f"{context_block}"
                    ),
                }
            ] + messages_to_send

    async def event_stream():
        full_reply = ""
        payload = {
            "model": req.model,
            "messages": messages_to_send,
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST", f"{OLLAMA_URL}/api/chat", json=payload
                ) as resp:
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        chunk = json.loads(line)
                        token = chunk.get("message", {}).get("content", "")
                        full_reply += token
                        yield json.dumps({
                            "token": token,
                            "conversation_id": conversation_id,
                            "sources": sources_used,
                            "done": chunk.get("done", False),
                        }) + "\n"
        except Exception as e:
            yield json.dumps({"error": str(e)}) + "\n"
            return

        save_message(conversation_id, "assistant", full_reply)

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)