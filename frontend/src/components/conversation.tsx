import { useEffect, useRef, useState } from "react";
import { Evaluation } from "@/components/evaluation";
import { PageViewer } from "@/components/page-viewer";
import { DocumentStatus } from "@/components/document-status";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import type { Conversation } from "@/lib/api";

type ConversationProps = {
  chat: Conversation;
  draft: string;
  busy: boolean;
  fallback: boolean;
  onDraft: (text: string) => void;
  onAsk: (imagePage?: number) => void;
  onIndexed: () => Promise<void>;
  onDelete: () => void;
};

export function ConversationView({ chat, draft, busy, fallback, onDraft, onAsk, onIndexed, onDelete }: ConversationProps) {
  const [preview, setPreview] = useState<number>();
  const [review, setReview] = useState<number>();
  const [attached, setAttached] = useState<number>();
  const waiting = !chat.active_version;
  const [pendingPage, setPendingPage] = useState<number>();
  useEffect(() => {
    if (pendingPage && chat.visual_pages.includes(pendingPage)) {
      setAttached(pendingPage);
      setPendingPage(undefined);
    }
  }, [pendingPage, chat.visual_pages]);
  const thread = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setAttached(undefined);
    const area = thread.current;
    const latest = area?.querySelector("section:last-child");
    if (!area || !latest) return;
    const observer = new ResizeObserver(() => latest.scrollIntoView({ block: "start" }));
    observer.observe(area);
    return () => observer.disconnect();
  }, [chat.count]);

  return (
    <>
      <DocumentStatus key={chat.job?.id ?? "done"} onIndexed={onIndexed} chat={chat} busy={busy} fallback={fallback} onDelete={onDelete}
        onPreview={() => setPreview(1)} onReview={() => setReview(chat.count)} />
      {preview && (
        <PageViewer chat={chat} page={preview} onClose={() => setPreview(undefined)} onSelect={setPreview}
          onAttach={async page => {
            await onIndexed();
            setPreview(undefined);
            setPendingPage(page);
          }} />
      )}
      {review && (
        <Evaluation chat={chat} initial={review} onClose={() => setReview(undefined)}
          onPage={page => { setReview(undefined); setPreview(page); }} />
      )}
      <div className="thread" ref={thread}>
        {!chat.turns.length && (
          <div className="first-question">
            <h1>{waiting ? (chat.job?.status === "failed" ? "We couldn’t read this document" : "Preparing your document") : "What would you like to find?"}</h1>
            <p>{waiting ? (chat.job?.status === "failed" ? "Check the document status above." : "You can open another chat while the pages are processed.") : chat.text_enabled ? "Ask a question or open PDF pages to select a diagram." : "Search for a passage in the PDF."}</p>
          </div>
        )}
        <div className="messages" aria-live="polite">
          {chat.count > chat.turns.length && <small>Showing the last {chat.turns.length} questions</small>}
          {chat.turns.map(turn => (
            <section key={turn.number}>
              <h2>{turn.question}</h2>
              {turn.fallback && <p>A backup model answered using the printed text.</p>}
              {turn.text_unavailable && <p>The text model was unavailable. Here’s the closest passage.</p>}
              {turn.unverified && <p>The answer didn’t pass the citation checks.</p>}
              {turn.route === "excerpt" ? <blockquote>{turn.answer}</blockquote> : <div className="answer">{turn.answer}</div>}
              <div className="source-links">
                {[...new Set(turn.citations.map(c => c.page).concat(turn.page ? [turn.page] : []))].map(page => (
                  <Button className="citation" key={page} size="sm" variant="outline" onClick={() => setPreview(page)}>
                    Page {page}
                  </Button>
                ))}
                <Button size="sm" variant="ghost" onClick={() => setReview(turn.number)}>Review evidence</Button>
              </div>
              {turn.route === "vision" && <small>Image interpretation by Gemini. Check the original page for exact figures.</small>}
            </section>
          ))}
        </div>
      </div>
      {attached && (
        <div className="attached">Using page {attached} for this question
          <Button variant="ghost" size="sm" onClick={() => setAttached(undefined)}>Remove</Button>
        </div>
      )}
      <form className="composer" onSubmit={event => {
        event.preventDefault();
        if (!waiting) onAsk(attached);
      }}>
        <Textarea className="min-h-10 max-h-44 resize-none border-0 md:text-base focus-visible:ring-0"
          placeholder="Ask about this PDF"
          aria-label="Question"
          rows={1}
          required
          disabled={busy || waiting}
          maxLength={1000}
          value={draft}
          onChange={event => onDraft(event.target.value)}
          onKeyDown={event => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <Button type="submit" disabled={busy || waiting || !draft.trim()}>{busy ? "Sending…" : "Send"}</Button>
      </form>
    </>
  );
}
