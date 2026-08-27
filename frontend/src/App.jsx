import { useEffect, useRef, useState } from "react";

const API_BASE = "http://localhost:8000";

function useAutoScroll(deps) {
  const ref = useRef(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.scrollTop = ref.current.scrollHeight;
    }
  }, deps);
  return ref;
}

export default function App() {
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [files, setFiles] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [ollamaStatus, setOllamaStatus] = useState("checking");
  const [models, setModels] = useState([]);
  const [selectedModel, setSelectedModel] = useState("qwen2.5:7b");
  

  const scrollRef = useAutoScroll([messages]);

const loadDocuments = async () => {
  try {
    const res = await fetch(`${API_BASE}/documents`);
    const data = await res.json();
    setFiles(data);
  } catch {
    console.error("Could not load documents");
  }
};

// Poll health so the LED reflects whether Ollama is actually reachable
useEffect(() => {
    const checkHealth = async () => {
      try {
        const res = await fetch(`${API_BASE}/health`);
        const data = await res.json();
        setOllamaStatus(data.ollama === "ok" ? "online" : "offline");
      } catch {
        setOllamaStatus("offline");
      }
    };
    checkHealth();
    const interval = setInterval(checkHealth, 8000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    fetch(`${API_BASE}/models`)
      .then((r) => r.json())
      .then((d) => {
        if (d.models?.length) {
          setModels(d.models);
          setSelectedModel(d.models[0]);
        }
      })
      .catch(() => {});
    refreshConversations();
    loadDocuments();
  }, []);

  const refreshConversations = async () => {
    try {
      const res = await fetch(`${API_BASE}/conversations`);
      const data = await res.json();
      setConversations(data);
    } catch {
      // Backend not up yet — silently ignore, health indicator covers this
    }
  };

  const loadConversation = async (id) => {
    setActiveId(id);
    const res = await fetch(`${API_BASE}/conversations/${id}/messages`);
    const data = await res.json();
    setMessages(data);
  };
  

  const startNewChat = () => {
    setActiveId(null);
    setMessages([]);
  };
  const uploadFiles = async (selectedFiles) => {
  if (!selectedFiles.length) return;

  setUploading(true);

  try {
    for (const file of selectedFiles) {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch(`${API_BASE}/documents`, {
        method: "POST",
        body: formData,
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "Upload failed");
      }
    }

    await loadDocuments();
  } catch (error) {
    alert(`Upload failed: ${error.message}`);
  } finally {
    setUploading(false);
  }
};
  
  const sendMessage = async () => {
    const text = input.trim();
    if (!text || isStreaming) return;

    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setMessages((prev) => [...prev, { role: "assistant", content: "" }]);
    setIsStreaming(true);

    try {
      const res = await fetch(`${API_BASE}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          conversation_id: activeId,
          model: selectedModel,
        }),
      });

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop(); // keep incomplete line for next chunk

        for (const line of lines) {
          if (!line.trim()) continue;
          const parsed = JSON.parse(line);
          if (parsed.error) {
            setMessages((prev) => {
              const last = prev[prev.length - 1];
              const updated = { ...last, content: `⚠ Error: ${parsed.error}` };
              return [...prev.slice(0, -1), updated];
            });
            continue;
          }
          if (parsed.conversation_id && activeId === null) {
            setActiveId(parsed.conversation_id);
          }
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            const updated = {
              ...last,
              content: last.content + (parsed.token || ""),
            };
            return [...prev.slice(0, -1), updated];
          });
        }
      }
    } catch (e) {
      setMessages((prev) => {
        const last = prev[prev.length - 1];
        const updated = {
          ...last,
          content: `⚠ Could not reach backend: ${e.message}`,
        };
        return [...prev.slice(0, -1), updated];
      });
    } finally {
      setIsStreaming(false);
      refreshConversations();
    }
  };

  const deleteConversation = async (id, e) => {
    e.stopPropagation();
    await fetch(`${API_BASE}/conversations/${id}`, { method: "DELETE" });
    if (activeId === id) startNewChat();
    refreshConversations();
  };

  const deleteDocument = async (id) => {
    await fetch(`${API_BASE}/documents/${id}`, { method: "DELETE" });
    loadDocuments();
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">◧</span>
          <span>PERSONAL AI</span>
        </div>

        <button className="new-chat-btn" onClick={startNewChat}>
          + New chat
        </button>

        <div className="conversation-list">
          {conversations.map((c) => (
            <div
              key={c.id}
              className={`conversation-item ${activeId === c.id ? "active" : ""}`}
              onClick={() => loadConversation(c.id)}
            >
              <span className="conversation-title">{c.title}</span>
              <button
                className="delete-btn"
                onClick={(e) => deleteConversation(c.id, e)}
                aria-label="Delete conversation"
              >
                ×
              </button>
            </div>
          ))}
          {conversations.length === 0 && (
            <div className="empty-hint">No conversations yet.</div>
          )}
        </div>

        <div className="documents-section">
          <div className="documents-header">
            <span>DOCUMENTS</span>
          </div>
          <div className="documents-list">
            {files.map((d) => (
              <div key={d.id} className="document-item">
                <span className="document-name">{d.filename}</span>
                <button
                  className="delete-btn"
                  onClick={() => deleteDocument(d.id)}
                  aria-label="Remove document"
                >
                  ×
                </button>
              </div>
            ))}
            {files.length === 0 && (
              <div className="empty-hint">
                {uploading ? "Uploading…" : "No documents added."}
              </div>
            )}
          </div>
        </div>

        <div className="status-panel">
          <span className={`led ${ollamaStatus}`} />
          <span className="status-text">
            {ollamaStatus === "online"
              ? "Ollama connected — local only"
              : ollamaStatus === "offline"
                ? "Ollama unreachable"
                : "Checking..."}
          </span>
        </div>
      </aside>

      <main className="chat-area">
        <header className="chat-header">
          <span className="chat-header-label">MODEL</span>
          <select
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            className="model-select"
          >
            {models.length === 0 && <option>{selectedModel}</option>}
            {models.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </header>

        <div className="messages" ref={scrollRef}>
          {messages.length === 0 && (
            <div className="welcome">
              <p className="welcome-title">Nothing leaves this machine.</p>
              <p className="welcome-sub">
                Ask anything — this runs entirely on your laptop through Ollama.
              </p>
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`message ${m.role}`}>
              <div className="message-role">
                {m.role === "user" ? "YOU" : "AI"}
              </div>
              <div className="message-content">
                {m.content ||
                  (isStreaming && i === messages.length - 1 ? "…" : "")}
              </div>
            </div>
          ))}
        </div>

        <div className="composer">
          <label className="attach-btn" title="Add a document">
            📎
            <input
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.md,.csv"
              onChange={(e) => uploadFiles(Array.from(e.target.files))}
              disabled={uploading}
              style={{ display: "none" }}
            />
          </label>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type a message. Enter to send, Shift+Enter for a new line."
            rows={1}
          />
          <button
            className="send-btn"
            onClick={sendMessage}
            disabled={isStreaming || !input.trim()}
          >
            Send
          </button>
        </div>
      </main>
    </div>
  );
}
  