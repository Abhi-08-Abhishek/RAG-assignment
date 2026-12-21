"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { PanelLeft, X } from "lucide-react";
import { Access } from "@/components/access";
import { ConversationView } from "@/components/conversation";
import { Help } from "@/components/help";
import { MemoryPanel } from "@/components/memory-panel";
import { Sidebar } from "@/components/sidebar";
import { Button } from "@/components/ui/button";
import { Upload } from "@/components/upload";
import { api, ApiError, type Answer, type Conversation, type Memories, type Workspace } from "@/lib/api";
import { cn } from "@/lib/utils";

export default function Home() {
  const [user, setUser] = useState<Workspace>();
  const [notes, setNotes] = useState<Memories>();
  const [chat, setChat] = useState<Conversation>();
  const [answer, setAnswer] = useState<Answer>();
  const [draft, setDraft] = useState("");
  const [starting, setStarting] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [compact, setCompact] = useState(false);
  const [navOpen, setNavOpen] = useState(true);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  function closePanels() {
    setNavOpen(false);
    setMemoryOpen(false);
  }

  useEffect(() => {
    const small = window.matchMedia("(max-width: 940px)");
    function resize() {
      setCompact(small.matches);
      setNavOpen(!small.matches);
      setMemoryOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape" && small.matches) closePanels();
    }
    resize();
    small.addEventListener("change", resize);
    window.addEventListener("keydown", escape);
    return () => {
      small.removeEventListener("change", resize);
      window.removeEventListener("keydown", escape);
    };
  }, []);

  function showChat(next?: Conversation) {
    setChat(next);
    setDraft("");
    setAnswer(undefined);
    if (compact) setNavOpen(false);
  }

  function clearSession() {
    setUser(undefined);
    setNotes(undefined);
    showChat();
    setMemoryOpen(false);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (err) {
      const signedOut = err instanceof ApiError && err.status === 401;
      if (signedOut) clearSession();
      if (compact) closePanels();
      if (!signedOut || !starting) {
        setError(err instanceof ApiError ? err.message : "Couldn’t reach Polaris. Please try again.");
      }
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function load(id?: string) {
    const [workspace, memories] = await Promise.all([api<Workspace>("/workspace"), api<Memories>("/memories")]);
    const selected = id ?? workspace.chats[0]?.id;
    showChat(selected ? await api<Conversation>("/conversations/" + selected) : undefined);
    setUser(workspace);
    setNotes(memories);
  }

  useEffect(() => {
    void run(() => load()).finally(() => setStarting(false));
  }, []);

  function upload(files: FileList | null) {
    if (!files?.length || busy) return;
    const pdf = files[0];
    if (files.length !== 1 || !pdf.name.toLowerCase().endsWith(".pdf")) {
      setError("Choose one PDF at a time.");
      return;
    }
    if (pdf.size > 10 * 1024 * 1024) {
      setError("Choose a PDF up to 10 MB.");
      return;
    }
    const data = new FormData();
    data.append("file", pdf);
    void run(async () => {
      const { id } = await api<{ id: string }>("/conversations", "POST", data);
      await load(id);
    });
  }

  function ask(imagePage?: number) {
    if (!chat || !draft.trim() || busy) return;
    const path = "/conversations/" + chat.id;
    void run(async () => {
      const result = await api<Answer>(path + "/ask", "POST", { question: draft.trim(), image_page: imagePage });
      setDraft("");
      setAnswer(result);
      const updated = await api<Conversation>(path);
      setChat(updated);
      const { id, title, count } = updated;
      setUser(prev => prev && ({
        ...prev,
        chats: [{ id, title, count }, ...prev.chats.filter(item => item.id !== id)],
      }));
    });
  }

  const activeId = chat?.id;
  const refreshDocument = useCallback(async () => {
    if (!activeId) return;
    const next = await api<Conversation>("/conversations/" + activeId);
    setChat(prev => prev?.id === activeId && next.count >= prev.count ? next : prev);
  }, [activeId]);

  function deleteChat() {
    if (!chat || !confirm("Delete this PDF and its conversation? Your saved notes will stay.")) return;
    void run(async () => {
      await api("/conversations/" + chat.id, "DELETE");
      showChat();
      await load();
    });
  }

  if (starting) return <main className="grid min-h-dvh place-items-center" role="status">Opening Polaris…</main>;
  if (!user || !notes) {
    return (
      <Access
        error={error}
        busy={busy}
        clearError={() => setError("")}
        onSubmit={(path, data) => run(async () => {
          await api(path, "POST", data);
          await load();
        })}
      />
    );
  }

  const overlay = compact && (navOpen || memoryOpen);
  const choosePDF = () => file.current?.click();

  return (
    <main className={cn("workspace", navOpen && "show-nav", memoryOpen && "show-memory")}>
      <input hidden type="file" accept="application/pdf,.pdf" ref={file} onChange={event => {
        upload(event.target.files);
        event.target.value = "";
      }} />
      <header className="topbar" inert={overlay}>
        <Button
          variant="ghost" size="icon" aria-label="Chats" aria-controls="conversations"
          aria-expanded={navOpen} title={navOpen ? "Hide chats" : "Show chats"}
          onClick={() => setNavOpen(!navOpen)}
        >
          <PanelLeft aria-hidden />
        </Button>
        <span className="wordmark">Polaris</span>
        <Button variant="ghost" aria-expanded={memoryOpen} aria-controls="memory" onClick={() => setMemoryOpen(!memoryOpen)}>
          Memory
        </Button>
        <Help semantic={notes.semantic} />
      </header>

      {overlay && <div className="scrim" aria-hidden onClick={closePanels} />}
      <Sidebar
        user={user}
        active={chat?.id}
        busy={busy}
        onClose={closePanels}
        onStart={() => {
          setError("");
          if (!chat) choosePDF();
          showChat();
        }}
        onSelect={id => {
          if (id === chat?.id) {
            if (compact) setNavOpen(false);
            return;
          }
          void run(async () => showChat(await api<Conversation>("/conversations/" + id)));
        }}
        onLogout={() => run(async () => {
          await api("/logout", "POST");
          clearSession();
        })}
      />

      <article className="reader" inert={overlay}>
        {error && !overlay && (
          <div className="alert" role="alert">
            {error}
            <Button variant="ghost" size="icon" aria-label="Dismiss" onClick={() => setError("")}><X aria-hidden /></Button>
          </div>
        )}
        {chat ? (
          <ConversationView
            key={chat.id}
            chat={chat}
            draft={draft}
            busy={busy}
            fallback={answer?.search === "fallback"}
            onDraft={setDraft}
            onAsk={ask}
            onIndexed={refreshDocument}
            onDelete={deleteChat}
          />
        ) : (
          <Upload busy={busy} semantic={notes.semantic} onChoose={choosePDF} onDrop={upload} />
        )}
      </article>

      <MemoryPanel
        chat={chat}
        notes={notes}
        windowSize={user.window}
        draft={draft}
        answer={answer}
        busy={busy}
        onClose={() => setMemoryOpen(false)}
        onChange={(path, method, data) => run(async () => {
          setNotes(await api<Memories>(path, method, data));
          setAnswer(undefined);
        })}
      />
    </main>
  );
}
