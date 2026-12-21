import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError, type Conversation } from "@/lib/api";

type PageProps = {
  chat: Conversation;
  page: number;
  onClose: () => void;
  onSelect: (page: number) => void;
  onAttach: (page: number) => Promise<void>;
};

export function PageViewer({ chat, page, onSelect, onClose, onAttach }: PageProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const path = "/conversations/" + chat.id + "/pages/" + page;
  const approved = chat.visual_pages.includes(page);
  const processing = chat.job && chat.job.status !== "failed";

  useEffect(() => { dialog.current?.showModal(); }, []);

  async function attach() {
    setBusy(true);
    setError("");
    try {
      if (!approved) await api(path + "/analyze", "POST");
      await onAttach(page);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn’t analyze the page.");
    } finally {
      setBusy(false);
    }
  }

  function select(next: number) {
    if (next === page) return;
    setLoaded(false);
    setError("");
    onSelect(next);
  }

  return (
    <dialog className="viewer" ref={dialog} aria-label="PDF pages" onCancel={event => { if (busy) event.preventDefault(); }} onClose={onClose}>
      <div className="panel-heading">
        <h2>PDF pages</h2>
        <Button variant="ghost" size="icon" aria-label="Close" disabled={busy} onClick={onClose}><X aria-hidden /></Button>
      </div>
      <form className="page-controls" onSubmit={event => {
        event.preventDefault();
        select(Number(new FormData(event.currentTarget).get("page")));
      }}>
        <Button variant="outline" size="sm" disabled={busy || page <= 1} onClick={() => select(page - 1)}>Previous</Button>
        <Input key={page} type="number" name="page" className="w-18" aria-label="Page number" min={1}
          max={chat.page_count} disabled={busy} defaultValue={page} required />
        <span>of {chat.page_count}</span>
        <Button type="submit" size="sm" variant="ghost" disabled={busy}>Go</Button>
        <Button variant="outline" size="sm" disabled={busy || page >= chat.page_count} onClick={() => select(page + 1)}>Next</Button>
      </form>
      <div key={page} className="page-image">
        <img src={"/api/v1" + path + "/preview"} alt={"PDF page " + page}
          onLoad={() => setLoaded(true)} onError={() => setError("Couldn’t load the original page.")} />
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="vision-actions">
        <p>{chat.vision_enabled
          ? "Gemini receives this page for analysis. Its description becomes searchable in this chat."
          : "Gemini is unavailable. You can still read the page here."}</p>
        <Button disabled={busy || !loaded || !chat.vision_enabled || (!!processing && !approved)} onClick={attach}>
          {busy ? "Saving…" : approved ? "Use page in chat" : processing ? "Processing document…" : "Analyze with Gemini"}
        </Button>
      </div>
    </dialog>
  );
}
