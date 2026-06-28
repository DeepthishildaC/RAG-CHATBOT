from fastapi import FastAPI, Depends, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional
import uuid
import os

from db import init_db, get_connection
from auth import register_user, login_user, get_current_user
from rag import (
    extract_url_content, save_context, get_context,
    get_chat_history, save_message, build_prompt, query_ollama
)

app = FastAPI(title="RAG Chatbot")

# Init DB on startup
init_db()

# Serve static files
app.mount("/static", StaticFiles(directory="static"), name="static")


# ─── Models ───────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str

class LoginRequest(BaseModel):
    username: str
    password: str

class ChatRequest(BaseModel):
    chat_id: str
    message: str
    model: Optional[str] = "llama3"

class ProcessURLRequest(BaseModel):
    chat_id: str
    url: str

class SaveChatRequest(BaseModel):
    chat_id: Optional[str] = None
    title: Optional[str] = "New Chat"

class RenameChatRequest(BaseModel):
    title: str


# ─── Pages ────────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return FileResponse("static/login.html")

@app.get("/chat")
def chat_page():
    return FileResponse("static/chat.html")

@app.get("/login")
def login_page():
    return FileResponse("static/login.html")

@app.get("/register")
def register_page():
    return FileResponse("static/register.html")


# ─── Auth ─────────────────────────────────────────────────────────────────────

@app.post("/register")
def api_register(body: RegisterRequest):
    if not body.username or not body.email or not body.password:
        raise HTTPException(400, "All fields required")
    if len(body.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    return register_user(body.username, body.email, body.password)

@app.post("/login")
def api_login(body: LoginRequest):
    if not body.username or not body.password:
        raise HTTPException(400, "Username and password required")
    return login_user(body.username, body.password)


# ─── Chat Management ──────────────────────────────────────────────────────────

@app.post("/save_chat")
def api_save_chat(body: SaveChatRequest, user=Depends(get_current_user)):
    chat_id = body.chat_id or str(uuid.uuid4())
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["user_id"]))
    existing = cur.fetchone()
    if existing:
        conn.close()
        return {"chat_id": chat_id}
    cur.execute(
        "INSERT INTO chats (id, user_id, title) VALUES (?, ?, ?)",
        (chat_id, user["user_id"], body.title or "New Chat")
    )
    conn.commit()
    conn.close()
    return {"chat_id": chat_id}

@app.get("/load_chats")
def api_load_chats(user=Depends(get_current_user)):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, title, created_at, updated_at FROM chats WHERE user_id = ? ORDER BY updated_at DESC",
        (user["user_id"],)
    )
    rows = cur.fetchall()
    conn.close()
    return [{"id": r["id"], "title": r["title"], "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]

@app.delete("/delete_chat/{chat_id}")
def api_delete_chat(chat_id: str, user=Depends(get_current_user)):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["user_id"]))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(404, "Chat not found")
    cur.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
    cur.execute("DELETE FROM chat_contexts WHERE chat_id = ?", (chat_id,))
    cur.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    conn.commit()
    conn.close()
    return {"success": True}

@app.patch("/rename_chat/{chat_id}")
def api_rename_chat(chat_id: str, body: RenameChatRequest, user=Depends(get_current_user)):
    if not body.title.strip():
        raise HTTPException(400, "Title cannot be empty")
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["user_id"]))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(404, "Chat not found")
    cur.execute("UPDATE chats SET title = ? WHERE id = ?", (body.title.strip(), chat_id))
    conn.commit()
    conn.close()
    return {"success": True}

@app.get("/load_messages/{chat_id}")
def api_load_messages(chat_id: str, user=Depends(get_current_user)):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["user_id"]))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(404, "Chat not found")
    cur.execute(
        "SELECT role, content, created_at FROM messages WHERE chat_id = ? ORDER BY created_at ASC",
        (chat_id,)
    )
    rows = cur.fetchall()
    conn.close()
    return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in rows]

@app.get("/load_contexts/{chat_id}")
def api_load_contexts(chat_id: str, user=Depends(get_current_user)):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["user_id"]))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(404, "Chat not found")
    cur.execute(
        "SELECT url FROM chat_contexts WHERE chat_id = ? ORDER BY created_at DESC",
        (chat_id,)
    )
    rows = cur.fetchall()
    conn.close()
    return [{"url": r["url"]} for r in rows]


# ─── URL Processing ───────────────────────────────────────────────────────────

@app.post("/process_url")
def api_process_url(body: ProcessURLRequest, user=Depends(get_current_user)):
    if not body.url.strip():
        raise HTTPException(400, "URL is required")

    # Verify chat belongs to user
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM chats WHERE id = ? AND user_id = ?", (body.chat_id, user["user_id"]))
    if not cur.fetchone():
        conn.close()
        raise HTTPException(404, "Chat not found")
    conn.close()

    result = extract_url_content(body.url)
    if result["type"] == "error":
        raise HTTPException(400, result["content"])

    save_context(body.chat_id, result["url"], result["content"])

    preview = result["content"][:300] + "..." if len(result["content"]) > 300 else result["content"]
    return {
        "url": result["url"],
        "type": result["type"],
        "preview": preview,
        "char_count": len(result["content"])
    }


# ─── Chat ─────────────────────────────────────────────────────────────────────

@app.post("/chat")
async def api_chat(body: ChatRequest, user=Depends(get_current_user)):
    if not body.message.strip():
        raise HTTPException(400, "Message cannot be empty")

    # Verify chat belongs to user
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, title FROM chats WHERE id = ? AND user_id = ?", (body.chat_id, user["user_id"]))
    chat = cur.fetchone()
    if not chat:
        conn.close()
        raise HTTPException(404, "Chat not found")

    # Auto-title on first message
    if chat["title"] == "New Chat":
        auto_title = body.message[:50].strip()
        if len(body.message) > 50:
            auto_title += "..."
        cur.execute("UPDATE chats SET title = ? WHERE id = ?", (auto_title, body.chat_id))
        conn.commit()

    conn.close()

    # Build context and history
    context = get_context(body.chat_id)
    history = get_chat_history(body.chat_id, limit=10)

    # Build messages for LLM
    messages = build_prompt(body.message, context, history)

    # Query Ollama
    response = await query_ollama(messages, model=body.model or "llama3")

    # Save messages
    save_message(body.chat_id, "user", body.message)
    save_message(body.chat_id, "assistant", response)

    return {"response": response, "chat_id": body.chat_id}
