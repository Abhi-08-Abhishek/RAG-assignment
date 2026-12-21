import { useState } from "react";
import { Input } from "@/components/ui/input";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Workspace } from "@/lib/api";

type SidebarProps = {
  user: Workspace;
  active?: string;
  busy: boolean;
  onClose: () => void;
  onStart: () => void;
  onSelect: (id: string) => void;
  onLogout: () => void;
};

export function Sidebar({ user, active, busy, onClose, onStart, onSelect, onLogout }: SidebarProps) {
  const [filter, setFilter] = useState("");
  const search = filter.trim().toLowerCase();
  const chats = user.chats.filter(chat => chat.title.toLowerCase().includes(search));

  return (
    <nav id="conversations" aria-label="Conversations">
      <div className="panel-heading mobile-only">
        <h2>Chats</h2>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close" title="Close"><X aria-hidden /></Button>
      </div>
      <Button
        variant="outline"
        disabled={busy}
        onClick={() => {
          setFilter("");
          onStart();
        }}
      >
        New conversation
      </Button>

      <div className="chat-list">
        <h2>Recent chats</h2>
        {user.chats.length > 0 && (
          <Input
            type="search"
            aria-label="Search conversations"
            value={filter}
            placeholder="Search by filename"
            onChange={event => setFilter(event.target.value)}
          />
        )}
        {chats.map(chat => (
          <Button
            variant="ghost"
            className="chat-link"
            key={chat.id}
            disabled={busy}
            title={chat.title}
            aria-current={chat.id === active}
            onClick={() => onSelect(chat.id)}
          >
            <span>{chat.title}</span>
            {chat.count > 0 && <small>{chat.count} {chat.count === 1 ? "question" : "questions"}</small>}
          </Button>
        ))}
        {!chats.length && <p>{search ? "No matching filenames." : "No conversations yet."}</p>}
      </div>

      <div className="profile">
        <strong title={user.username}>{user.username}</strong>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onLogout}>Sign out</Button>
      </div>
    </nav>
  );
}
