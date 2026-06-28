// ── State ──────────────────────────────────────────
const state = {
  token: localStorage.getItem('token'),
  username: localStorage.getItem('username'),
  currentChatId: null,
  chats: [],
  loadedUrls: [],
  isTyping: false,
  contextMenuTarget: null,
};

// ── Init ───────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  if (!state.token) {
    window.location.href = '/login';
    return;
  }

  // Set user display
  const name = state.username || 'User';
  document.getElementById('user-name').textContent = name;
  document.getElementById('user-avatar').textContent = name[0].toUpperCase();

  // Input listener for send button
  const textarea = document.getElementById('msg-input');
  textarea.addEventListener('input', () => {
    document.getElementById('send-btn').disabled = !textarea.value.trim();
  });

  loadChats();
  hideContextMenu();

  // Close context menu on outside click
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.context-menu') && !e.target.closest('.chat-item-menu')) {
      hideContextMenu();
    }
  });

  // Close URL modal on outside click
  document.addEventListener('click', (e) => {
    const modal = document.getElementById('url-modal');
    if (modal.style.display !== 'none' && !e.target.closest('.url-modal') && !e.target.closest('.add-url-btn')) {
      closeUrlModal();
    }
  });
});

// ── Auth ───────────────────────────────────────────
function logout() {
  localStorage.removeItem('token');
  localStorage.removeItem('username');
  localStorage.removeItem('user_id');
  window.location.href = '/login';
}

// ── API helper ─────────────────────────────────────
async function api(method, path, body = null) {
  const opts = {
    method,
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${state.token}`
    }
  };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  if (res.status === 401) {
    logout();
    return null;
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Unknown error' }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// ── Chats ──────────────────────────────────────────
async function loadChats() {
  try {
    state.chats = await api('GET', '/load_chats') || [];
    renderChatList();
  } catch (e) {
    console.error('Failed to load chats', e);
  }
}

function renderChatList(filter = '') {
  const listEl = document.getElementById('chat-list');
  const filtered = state.chats.filter(c =>
    c.title.toLowerCase().includes(filter.toLowerCase())
  );

  if (filtered.length === 0) {
    listEl.innerHTML = `<div class="chat-list-empty">${filter ? 'No chats found' : 'No chats yet'}</div>`;
    return;
  }

  listEl.innerHTML = filtered.map(chat => `
    <div class="chat-item ${chat.id === state.currentChatId ? 'active' : ''}"
         data-id="${chat.id}"
         onclick="selectChat('${chat.id}')">
      <span class="chat-item-title">${escHtml(chat.title)}</span>
      <button class="chat-item-menu" onclick="showContextMenu(event, '${chat.id}')" title="Options">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="5" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="12" cy="19" r="1" fill="currentColor"/>
        </svg>
      </button>
    </div>
  `).join('');
}

function filterChats(val) {
  renderChatList(val);
}

async function newChat() {
  const chatId = generateId();
  try {
    await api('POST', '/save_chat', { chat_id: chatId, title: 'New Chat' });
    state.currentChatId = chatId;
    state.loadedUrls = [];
    state.chats.unshift({ id: chatId, title: 'New Chat', created_at: new Date().toISOString(), updated_at: new Date().toISOString() });
    renderChatList();
    clearMessages();
    document.getElementById('chat-title-display').textContent = 'New Chat';
    document.getElementById('context-badge').style.display = 'none';
    document.getElementById('loaded-urls').innerHTML = '';
    document.getElementById('msg-input').focus();
    if (window.innerWidth <= 768) closeSidebar();
  } catch (e) {
    showToast('Failed to create chat: ' + e.message, 'error');
  }
}

async function selectChat(chatId) {
  state.currentChatId = chatId;
  state.loadedUrls = [];

  // Update active state
  document.querySelectorAll('.chat-item').forEach(el => {
    el.classList.toggle('active', el.dataset.id === chatId);
  });

  clearMessages();
  hideContextMenu();

  const chat = state.chats.find(c => c.id === chatId);
  if (chat) {
    document.getElementById('chat-title-display').textContent = chat.title;
  }

  try {
    // Load messages
    const messages = await api('GET', `/load_messages/${chatId}`) || [];
    const messagesEl = document.getElementById('messages-list');

    if (messages.length === 0) {
      document.getElementById('welcome-screen').style.display = 'flex';
    } else {
      document.getElementById('welcome-screen').style.display = 'none';
      messages.forEach(m => appendMessage(m.role, m.content, false));
      scrollToBottom();
    }

    // Load contexts
    const contexts = await api('GET', `/load_contexts/${chatId}`) || [];
    state.loadedUrls = contexts.map(c => c.url);
    renderLoadedUrls();
    updateContextBadge();
  } catch (e) {
    showToast('Failed to load chat: ' + e.message, 'error');
  }

  if (window.innerWidth <= 768) closeSidebar();
}

// ── Context Menu ───────────────────────────────────
function showContextMenu(e, chatId) {
  e.stopPropagation();
  state.contextMenuTarget = chatId;
  const menu = document.getElementById('context-menu');
  menu.style.display = 'block';
  const rect = e.currentTarget.getBoundingClientRect();
  let top = rect.bottom + 4;
  let left = rect.left;
  if (left + 160 > window.innerWidth) left = window.innerWidth - 164;
  if (top + 80 > window.innerHeight) top = rect.top - 80;
  menu.style.top = top + 'px';
  menu.style.left = left + 'px';
}

function hideContextMenu() {
  document.getElementById('context-menu').style.display = 'none';
  state.contextMenuTarget = null;
}

async function renameChat() {
  const chatId = state.contextMenuTarget;
  hideContextMenu();
  if (!chatId) return;
  const chat = state.chats.find(c => c.id === chatId);
  const newTitle = prompt('Rename chat:', chat?.title || '');
  if (!newTitle || !newTitle.trim()) return;
  try {
    await api('PATCH', `/rename_chat/${chatId}`, { title: newTitle.trim() });
    const idx = state.chats.findIndex(c => c.id === chatId);
    if (idx !== -1) state.chats[idx].title = newTitle.trim();
    if (chatId === state.currentChatId) {
      document.getElementById('chat-title-display').textContent = newTitle.trim();
    }
    renderChatList();
  } catch (e) {
    showToast('Failed to rename: ' + e.message, 'error');
  }
}

async function deleteChat() {
  const chatId = state.contextMenuTarget;
  hideContextMenu();
  if (!chatId) return;
  if (!confirm('Delete this chat? This cannot be undone.')) return;
  try {
    await api('DELETE', `/delete_chat/${chatId}`);
    state.chats = state.chats.filter(c => c.id !== chatId);
    renderChatList();
    if (chatId === state.currentChatId) {
      state.currentChatId = null;
      state.loadedUrls = [];
      clearMessages();
      document.getElementById('chat-title-display').textContent = 'RAG Chatbot';
      document.getElementById('context-badge').style.display = 'none';
      document.getElementById('loaded-urls').innerHTML = '';
      document.getElementById('welcome-screen').style.display = 'flex';
    }
  } catch (e) {
    showToast('Failed to delete: ' + e.message, 'error');
  }
}

// ── URL Processing ─────────────────────────────────
function openUrlModal() {
  if (!state.currentChatId) {
    showToast('Create a new chat first!', 'error');
    return;
  }
  const modal = document.getElementById('url-modal');
  modal.style.display = 'block';
  document.getElementById('url-input').value = '';
  document.getElementById('url-input').focus();
}

function closeUrlModal() {
  document.getElementById('url-modal').style.display = 'none';
  document.getElementById('url-input').value = '';
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    closeUrlModal();
    hideContextMenu();
  }
});

// Fix: add keydown handler to url input
document.addEventListener('DOMContentLoaded', () => {
  const urlInput = document.getElementById('url-input');
  if (urlInput) {
    urlInput.addEventListener('keydown', e => {
      if (e.key === 'Enter') processUrl();
    });
  }
});

async function processUrl() {
  const urlInput = document.getElementById('url-input');
  const url = urlInput.value.trim();
  if (!url) return;

  const btn = document.getElementById('url-submit-btn');
  btn.disabled = true;
  btn.textContent = 'Loading...';

  showToast('Extracting content from URL...', 'loading');

  try {
    const result = await api('POST', '/process_url', {
      chat_id: state.currentChatId,
      url
    });

    if (!state.loadedUrls.includes(result.url)) {
      state.loadedUrls.push(result.url);
    }

    renderLoadedUrls();
    updateContextBadge();
    closeUrlModal();
    clearToast();

    showToast(`✓ Loaded: ${result.type === 'youtube' ? 'YouTube video' : 'webpage'} (${result.char_count.toLocaleString()} chars)`, 'success');
    setTimeout(clearToast, 3000);

    // Auto-hide welcome screen and send a summary prompt
    document.getElementById('welcome-screen').style.display = 'none';

    // Add a system-style message showing URL was loaded
    appendUrlLoadedMessage(result.url, result.type, result.preview);

  } catch (e) {
    clearToast();
    showToast('Error: ' + e.message, 'error');
    setTimeout(clearToast, 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Load URL';
  }
}

function appendUrlLoadedMessage(url, type, preview) {
  const icon = type === 'youtube'
    ? `<svg width="14" height="14" viewBox="0 0 24 24" fill="red"><path d="M19.59 6.69a4.83 4.83 0 0 1-3.77-2.76C14.19 1.53 12.31 1 10 1c-4.97 0-9 4.03-9 9s4.03 9 9 9c4.97 0 9-4.03 9-9 0-1.26-.24-2.46-.67-3.54zm-8.22 6.17L9 11.38V8.62l3.68 2.06-1.31.74-.38.21-.62.23z"/></svg>`
    : `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`;

  const msgEl = document.createElement('div');
  msgEl.style.cssText = `
    display: flex;
    justify-content: center;
    padding: 8px 24px;
  `;
  msgEl.innerHTML = `
    <div style="
      background: rgba(16,163,127,0.08);
      border: 1px solid rgba(16,163,127,0.2);
      border-radius: 10px;
      padding: 12px 16px;
      max-width: 680px;
      width: 100%;
      font-size: 0.85rem;
      color: #8e8ea0;
    ">
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;color:#10a37f;font-weight:600;">
        ${icon}
        <span>Content loaded: ${escHtml(url.length > 60 ? url.slice(0, 60) + '...' : url)}</span>
      </div>
      <div style="color:#666;font-size:0.8rem;line-height:1.4;">${escHtml(preview)}</div>
    </div>
  `;
  document.getElementById('messages-list').appendChild(msgEl);
  scrollToBottom();
}

function renderLoadedUrls() {
  const container = document.getElementById('loaded-urls');
  container.innerHTML = state.loadedUrls.map((url, i) => `
    <div class="url-tag">
      <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
      <span title="${escHtml(url)}">${escHtml(url.length > 35 ? url.slice(0, 35) + '...' : url)}</span>
    </div>
  `).join('');
}

function updateContextBadge() {
  const badge = document.getElementById('context-badge');
  const count = document.getElementById('context-count');
  if (state.loadedUrls.length > 0) {
    badge.style.display = 'flex';
    count.textContent = `${state.loadedUrls.length} URL${state.loadedUrls.length > 1 ? 's' : ''} loaded`;
  } else {
    badge.style.display = 'none';
  }
}

// ── Messaging ──────────────────────────────────────
async function sendMessage() {
  const textarea = document.getElementById('msg-input');
  const message = textarea.value.trim();
  if (!message || state.isTyping) return;

  // Ensure there's a chat
  if (!state.currentChatId) {
    const chatId = generateId();
    try {
      await api('POST', '/save_chat', { chat_id: chatId, title: message.slice(0, 50) });
      state.currentChatId = chatId;
      state.chats.unshift({ id: chatId, title: message.slice(0, 50), created_at: new Date().toISOString(), updated_at: new Date().toISOString() });
      renderChatList();
    } catch (e) {
      showToast('Failed to create chat: ' + e.message, 'error');
      return;
    }
  }

  // Clear input
  textarea.value = '';
  textarea.style.height = 'auto';
  document.getElementById('send-btn').disabled = true;

  // Hide welcome
  document.getElementById('welcome-screen').style.display = 'none';

  // Append user message
  appendMessage('user', message);

  // Show typing
  state.isTyping = true;
  const typingEl = appendTypingIndicator();

  try {
    const result = await api('POST', '/chat', {
      chat_id: state.currentChatId,
      message,
      model: 'llama3'
    });

    typingEl.remove();
    appendMessage('assistant', result.response);

    // Update chat title in sidebar
    const chat = state.chats.find(c => c.id === state.currentChatId);
    if (chat && chat.title === 'New Chat') {
      chat.title = message.slice(0, 50) + (message.length > 50 ? '...' : '');
      document.getElementById('chat-title-display').textContent = chat.title;
      renderChatList();
    }

  } catch (e) {
    typingEl.remove();
    appendMessage('assistant', `⚠️ Error: ${e.message}`);
  } finally {
    state.isTyping = false;
  }
}

function appendMessage(role, content, scroll = true) {
  const list = document.getElementById('messages-list');
  const isUser = role === 'user';

  const row = document.createElement('div');
  row.className = `message-row ${isUser ? 'user' : 'bot'}`;

  const avatarLetter = isUser ? (state.username?.[0]?.toUpperCase() || 'U') : 'R';
  const avatarClass = isUser ? 'user-av' : 'bot-av';

  const formattedContent = isUser ? escHtml(content) : formatBotContent(content);

  row.innerHTML = `
    <div class="message-inner">
      ${!isUser ? `<div class="msg-avatar ${avatarClass}">${avatarLetter}</div>` : ''}
      <div class="msg-content">${formattedContent}</div>
      ${isUser ? `<div class="msg-avatar ${avatarClass}">${avatarLetter}</div>` : ''}
    </div>
  `;

  list.appendChild(row);
  if (scroll) scrollToBottom();
  return row;
}

function appendTypingIndicator() {
  const list = document.getElementById('messages-list');
  const row = document.createElement('div');
  row.className = 'message-row bot';
  row.innerHTML = `
    <div class="message-inner">
      <div class="msg-avatar bot-av">R</div>
      <div class="msg-content">
        <div class="typing-indicator">
          <div class="typing-dot"></div>
          <div class="typing-dot"></div>
          <div class="typing-dot"></div>
        </div>
      </div>
    </div>
  `;
  list.appendChild(row);
  scrollToBottom();
  return row;
}

function formatBotContent(text) {
  // Basic markdown-like formatting
  let html = escHtml(text);

  // Code blocks
  html = html.replace(/```(\w*)\n?([\s\S]*?)```/g, (_, lang, code) =>
    `<pre><code>${code.trim()}</code></pre>`
  );

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

  // Bold
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

  // Italic
  html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');

  // Headers
  html = html.replace(/^### (.+)$/gm, '<br><strong>$1</strong>');
  html = html.replace(/^## (.+)$/gm, '<br><strong style="font-size:1.05em">$1</strong>');
  html = html.replace(/^# (.+)$/gm, '<br><strong style="font-size:1.1em">$1</strong>');

  // Bullet points
  html = html.replace(/^[\*\-] (.+)$/gm, '• $1');
  html = html.replace(/^\d+\. (.+)$/gm, (m, p1, offset, str) => {
    const num = m.match(/^(\d+)/)[1];
    return `${num}. ${p1}`;
  });

  // Line breaks
  html = html.replace(/\n/g, '<br>');

  return html;
}

function clearMessages() {
  document.getElementById('messages-list').innerHTML = '';
  document.getElementById('welcome-screen').style.display = 'flex';
}

function scrollToBottom() {
  const container = document.getElementById('messages-container');
  container.scrollTop = container.scrollHeight;
}

// ── Input Handling ─────────────────────────────────
function handleKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    if (!state.isTyping) sendMessage();
  }
}

function autoResize(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 200) + 'px';
}

function insertSuggestion(text) {
  const textarea = document.getElementById('msg-input');
  textarea.value = text;
  textarea.focus();
  document.getElementById('send-btn').disabled = false;
  autoResize(textarea);
}

// ── Sidebar ────────────────────────────────────────
function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
}

function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
}

// ── Toast ──────────────────────────────────────────
let toastEl = null;

function showToast(msg, type = 'info') {
  clearToast();
  toastEl = document.createElement('div');
  toastEl.className = `toast ${type}`;
  toastEl.textContent = msg;
  document.body.appendChild(toastEl);
}

function clearToast() {
  if (toastEl) { toastEl.remove(); toastEl = null; }
}

// ── Utils ──────────────────────────────────────────
function generateId() {
  return 'chat_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
