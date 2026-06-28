import re
import httpx
from bs4 import BeautifulSoup
from urllib.parse import urlparse, parse_qs
from db import get_connection


def extract_youtube_id(url: str):
    patterns = [
        r"youtube\.com/watch\?v=([a-zA-Z0-9_-]{11})",
        r"youtu\.be/([a-zA-Z0-9_-]{11})",
        r"youtube\.com/embed/([a-zA-Z0-9_-]{11})",
        r"youtube\.com/shorts/([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def get_youtube_transcript(video_id: str) -> str:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript_list = YouTubeTranscriptApi.get_transcript(video_id)
        text = " ".join([entry["text"] for entry in transcript_list])
        return text
    except Exception:
        return ""


def get_youtube_info(url: str) -> str:
    video_id = extract_youtube_id(url)
    if not video_id:
        return ""

    content_parts = []

    # Try oEmbed for title/description
    try:
        oembed_url = f"https://www.youtube.com/oembed?url={url}&format=json"
        response = httpx.get(oembed_url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            title = data.get("title", "")
            author = data.get("author_name", "")
            if title:
                content_parts.append(f"Video Title: {title}")
            if author:
                content_parts.append(f"Channel: {author}")
    except Exception:
        pass

    # Try transcript
    transcript = get_youtube_transcript(video_id)
    if transcript:
        content_parts.append(f"\nVideo Transcript:\n{transcript[:8000]}")
    else:
        content_parts.append("\n[Transcript not available for this video]")
        # Fallback: scrape YouTube page
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            resp = httpx.get(url, headers=headers, timeout=15, follow_redirects=True)
            soup = BeautifulSoup(resp.text, "html.parser")

            # Extract meta description
            meta_desc = soup.find("meta", attrs={"name": "description"})
            if meta_desc and meta_desc.get("content"):
                content_parts.append(f"\nVideo Description: {meta_desc['content']}")

            # Extract og:description
            og_desc = soup.find("meta", attrs={"property": "og:description"})
            if og_desc and og_desc.get("content"):
                content_parts.append(f"\nAdditional Info: {og_desc['content']}")
        except Exception:
            pass

    return "\n".join(content_parts)


def clean_html_content(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    # Remove unwanted tags
    for tag in soup(["script", "style", "nav", "footer", "header", "aside",
                     "advertisement", "iframe", "noscript", "form", "button",
                     "input", "select", "textarea", "meta", "link"]):
        tag.decompose()

    # Remove elements with ad-related classes/ids
    ad_patterns = ["ad", "advertisement", "cookie", "popup", "modal", "banner",
                   "sidebar", "newsletter", "subscribe", "social", "share"]
    for pattern in ad_patterns:
        for el in soup.find_all(class_=re.compile(pattern, re.I)):
            el.decompose()
        for el in soup.find_all(id=re.compile(pattern, re.I)):
            el.decompose()

    # Try to find main content area
    main_content = None
    for selector in ["article", "main", "[role='main']", ".content", ".post-content",
                     ".article-body", ".entry-content", "#content", "#main"]:
        main_content = soup.select_one(selector)
        if main_content:
            break

    target = main_content if main_content else soup

    # Get text
    lines = []
    for element in target.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th",
                                     "blockquote", "pre", "code", "span", "div"]):
        text = element.get_text(separator=" ", strip=True)
        if len(text) > 30:  # Skip very short fragments
            lines.append(text)

    # Deduplicate while preserving order
    seen = set()
    unique_lines = []
    for line in lines:
        normalized = re.sub(r'\s+', ' ', line).strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            unique_lines.append(normalized)

    full_text = "\n\n".join(unique_lines)

    # Clean up excessive whitespace
    full_text = re.sub(r'\n{3,}', '\n\n', full_text)
    full_text = re.sub(r' {2,}', ' ', full_text)

    return full_text.strip()


def extract_url_content(url: str) -> dict:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    # Handle YouTube
    if "youtube.com" in url or "youtu.be" in url:
        content = get_youtube_info(url)
        if content:
            return {"url": url, "content": content, "type": "youtube"}
        else:
            return {"url": url, "content": "Could not extract YouTube video information.", "type": "youtube"}

    # General web content
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
        response = httpx.get(url, headers=headers, timeout=20, follow_redirects=True)
        response.raise_for_status()

        content_type = response.headers.get("content-type", "")
        if "text/html" not in content_type and "text/plain" not in content_type:
            return {"url": url, "content": f"Cannot extract content from this file type: {content_type}", "type": "error"}

        cleaned = clean_html_content(response.text)

        if not cleaned or len(cleaned) < 100:
            return {"url": url, "content": "Could not extract meaningful content from this page.", "type": "error"}

        # Limit content size
        if len(cleaned) > 12000:
            cleaned = cleaned[:12000] + "\n\n[Content truncated for processing]"

        return {"url": url, "content": cleaned, "type": "webpage"}

    except httpx.TimeoutException:
        return {"url": url, "content": "Request timed out. The page took too long to respond.", "type": "error"}
    except httpx.HTTPStatusError as e:
        return {"url": url, "content": f"HTTP error {e.response.status_code} when accessing the URL.", "type": "error"}
    except Exception as e:
        return {"url": url, "content": f"Failed to extract content: {str(e)}", "type": "error"}


def save_context(chat_id: str, url: str, content: str):
    conn = get_connection()
    cur = conn.cursor()
    # Remove old context for same URL in same chat
    cur.execute("DELETE FROM chat_contexts WHERE chat_id = ? AND url = ?", (chat_id, url))
    cur.execute(
        "INSERT INTO chat_contexts (chat_id, url, content) VALUES (?, ?, ?)",
        (chat_id, url, content)
    )
    conn.commit()
    conn.close()


def get_context(chat_id: str) -> str:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT url, content FROM chat_contexts WHERE chat_id = ? ORDER BY created_at DESC LIMIT 5",
        (chat_id,)
    )
    rows = cur.fetchall()
    conn.close()
    if not rows:
        return ""
    parts = []
    for row in rows:
        parts.append(f"[Source: {row['url']}]\n{row['content']}")
    return "\n\n---\n\n".join(parts)


def get_chat_history(chat_id: str, limit: int = 10) -> list:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY created_at DESC LIMIT ?",
        (chat_id, limit)
    )
    rows = cur.fetchall()
    conn.close()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def save_message(chat_id: str, role: str, content: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
        (chat_id, role, content)
    )
    cur.execute(
        "UPDATE chats SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (chat_id,)
    )
    conn.commit()
    conn.close()


def build_prompt(user_message: str, context: str, history: list) -> list:
    system_content = """You are a helpful, intelligent AI assistant with access to web content provided by the user. 
    
When context from URLs is provided:
- Analyze it thoroughly and answer questions based on it
- Summarize clearly and concisely when asked
- Extract key information, insights, and themes
- If asked about a YouTube video, explain the content from the transcript or description
- If asked to explain a website/article, provide a clear structured summary

When no context is provided:
- Answer from your general knowledge
- Be helpful, friendly, and thorough

Always format responses in a clear, readable way. Use bullet points, numbered lists, or headers when appropriate."""

    messages = [{"role": "system", "content": system_content}]

    if context:
        messages.append({
            "role": "user",
            "content": f"I've provided the following web content for our conversation:\n\n{context}\n\nPlease use this as context for my questions."
        })
        messages.append({
            "role": "assistant",
            "content": "I've read and analyzed the content you provided. I'm ready to answer your questions about it."
        })

    for msg in history[-8:]:
        messages.append({"role": msg["role"], "content": msg["content"]})

    messages.append({"role": "user", "content": user_message})

    return messages


async def query_ollama(messages: list, model: str = "llama3") -> str:
    import httpx

    # Build a simple prompt for Ollama
    prompt_parts = []
    for msg in messages:
        role = msg["role"]
        content = msg["content"]
        if role == "system":
            prompt_parts.append(f"<|system|>\n{content}")
        elif role == "user":
            prompt_parts.append(f"<|user|>\n{content}")
        elif role == "assistant":
            prompt_parts.append(f"<|assistant|>\n{content}")

    prompt_parts.append("<|assistant|>")
    full_prompt = "\n".join(prompt_parts)

    payload = {
        "model": model,
        "prompt": full_prompt,
        "stream": False,
        "options": {
            "temperature": 0.7,
            "top_p": 0.9,
            "num_predict": 1024,
        }
    }

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            # Try primary model
            try:
                response = await client.post("http://localhost:11434/api/generate", json=payload)
                if response.status_code == 200:
                    data = response.json()
                    return data.get("response", "No response generated.").strip()
            except Exception:
                pass

            # Try mistral fallback
            if model != "mistral":
                payload["model"] = "mistral"
                try:
                    response = await client.post("http://localhost:11434/api/generate", json=payload)
                    if response.status_code == 200:
                        data = response.json()
                        return data.get("response", "No response generated.").strip()
                except Exception:
                    pass

            # Try any available model
            try:
                tags_resp = await client.get("http://localhost:11434/api/tags")
                if tags_resp.status_code == 200:
                    models = tags_resp.json().get("models", [])
                    if models:
                        payload["model"] = models[0]["name"]
                        response = await client.post("http://localhost:11434/api/generate", json=payload)
                        if response.status_code == 200:
                            data = response.json()
                            return data.get("response", "No response generated.").strip()
            except Exception:
                pass

            return "⚠️ Could not connect to Ollama. Please make sure Ollama is running (`ollama serve`) and you have a model installed (`ollama pull llama3`)."

    except Exception as e:
        return f"⚠️ Error communicating with Ollama: {str(e)}\n\nMake sure Ollama is running with `ollama serve`."
