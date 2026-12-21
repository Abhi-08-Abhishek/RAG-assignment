import { useState } from "react";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, type Answer, type Conversation, type Memories } from "@/lib/api";

type MemoryProps = {
  chat?: Conversation;
  notes: Memories;
  windowSize: number;
  draft: string;
  answer?: Answer;
  busy: boolean;
  onClose: () => void;
  onChange: (path: string, method: "POST" | "DELETE", body?: object) => Promise<boolean>;
};

export function MemoryPanel({ chat, notes, windowSize, draft, answer, busy, onClose, onChange }: MemoryProps) {
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<string[]>();
  const [searching, setSearching] = useState(false);
  const [warning, setWarning] = useState("");
  const recent = chat?.turns.slice(-windowSize) ?? [];
  const pending = notes.pending_deletes > 0 || notes.items.some(note => !note.indexed);
  const visible = notes.items.filter(note => !matches || matches.includes(note.text));

  function filter(value: string) {
    setQuery(value);
    setMatches(undefined);
    setWarning("");
  }

  async function search() {
    setSearching(true);
    setWarning("");
    try {
      const result = await api<{ matches: string[]; status: string }>("/memories/search", "POST", { question: query });
      if (result.status === "searched") setMatches(result.matches);
      else setWarning("Search is unavailable right now.");
    } catch {
      setWarning("Couldn’t search your notes. Try again.");
    } finally {
      setSearching(false);
    }
  }

  async function save() {
    if (await onChange("/memories", "POST", { text })) {
      setText("");
      filter("");
    }
  }

  async function forget(id: string) {
    if (!confirm("Remove this note from all your chats?")) return;
    if (await onChange("/memories/" + id, "DELETE")) filter("");
  }

  return (
    <aside id="memory" aria-label="Conversation memory">
      <div className="panel-heading">
        <h2>Memory</h2>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close" title="Close"><X aria-hidden /></Button>
      </div>

      {draft.trim() && <section><h3>Current question</h3><p>{draft}</p></section>}
      {recent.length > 0 && (
        <section>
          <h3>Recent questions</h3>
          <ol>
            {recent.map(turn => <li key={turn.number} value={turn.number}>{turn.question}</li>)}
          </ol>
        </section>
      )}
      {chat?.summary && <section><h3>Earlier in this chat</h3><p>{chat.summary}</p></section>}

      <section>
        <h3>Saved notes</h3>
        <p>Notes are available across your chats.</p>
        {notes.semantic && notes.items.some(note => note.indexed) && (
          <form className="note-search" onSubmit={event => { event.preventDefault(); void search(); }}>
            <Input
              type="search"
              aria-label="Search by meaning"
              placeholder="Search by meaning"
              value={query}
              maxLength={1000}
              disabled={searching}
              onChange={event => filter(event.target.value)}
            />
            <Button type="submit" variant="outline" disabled={busy || searching || !query.trim()}>Search</Button>
          </form>
        )}
        {warning && <p role="alert">{warning}</p>}
        {matches && !visible.length && <p>No matching notes.</p>}
        {visible.map(note => (
          <div className="note" key={note.id}>
            <p>{note.text}</p>
            <div>
              <small>{note.indexed ? "Searchable" : "Saved locally"}</small>
              <Button variant="ghost" size="sm" disabled={busy || searching} onClick={() => forget(note.id)}>Remove</Button>
            </div>
          </div>
        ))}
        {notes.pending_deletes > 0 && <p role="alert">Still waiting to remove {notes.pending_deletes} from search.</p>}
        {notes.semantic && pending && (
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => onChange("/memories/sync", "POST")}>
            Sync pending changes
          </Button>
        )}
        <form className="note-form" onSubmit={event => { event.preventDefault(); void save(); }}>
          <Textarea
            aria-label="New note"
            disabled={busy}
            maxLength={400}
            value={text}
            placeholder="Write a note"
            onChange={event => setText(event.target.value)}
          />
          <Button type="submit" variant="outline" disabled={busy || searching || !text.trim()}>Save note</Button>
        </form>
        {notes.semantic && <small>Pinecone uses your notes and questions to find matches.</small>}
        {answer?.recall_status === "unavailable" && <p role="alert">Saved notes weren’t available for the last search.</p>}
        {answer?.recall_status === "searched" && <p>Notes matching your last question: {answer.matches.length}</p>}
      </section>
    </aside>
  );
}
