import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError, type Conversation, type IndexState } from "@/lib/api";

type StatusProps = {
  chat: Conversation;
  busy: boolean;
  fallback: boolean;
  onDelete: () => void;
  onPreview: () => void;
  onReview: () => void;
  onIndexed: () => Promise<void>;
};

const stages: Record<string, string> = {
  queued: "Waiting for a worker", screening: "Checking file", parsing: "Reading pages",
  storing: "Saving sources", analyzing: "Analyzing image", embedding: "Indexing passages",
  verifying: "Verifying search results",
};

export function DocumentStatus({ chat, busy, fallback, onDelete, onPreview, onReview, onIndexed }: StatusProps) {
  const [problem, setProblem] = useState("");
  const [retrying, setRetrying] = useState(false);
  const [progress, setProgress] = useState(chat.job);
  const path = "/conversations/" + chat.id + "/index";
  const ready = chat.configured && chat.index_state === "ready";
  const failed = chat.job?.status === "failed";
  const pending = !!chat.job && !failed;
  const canRetry = failed && !["blocked", "invalid", "refused"].includes(chat.job?.error ?? "");

  useEffect(() => {
    if (!pending) return;
    let stopped = false;
    let delay = 900;
    let timer = setTimeout(poll, delay);
    async function poll() {
      try {
        const info = await api<IndexState>(path);
        if (stopped) return;
        setProblem("");
        if (!info.job || info.job.status === "failed" || info.active_version !== chat.active_version) {
          await onIndexed();
          return;
        }
        setProgress(info.job);
      } catch {
        if (stopped) return;
        setProblem("Waiting to reconnect…");
      }
      delay = Math.min(5000, delay + 400);
      if (!stopped) timer = setTimeout(poll, delay);
    }
    return () => { stopped = true; clearTimeout(timer); };
  }, [pending, path, chat.active_version, chat.job?.id, onIndexed]);

  async function retry() {
    setRetrying(true);
    try {
      await api(path, "POST");
      setProblem("");
      await onIndexed();
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : "Couldn’t start processing.");
    } finally {
      setRetrying(false);
    }
  }

  function searchStatus() {
    if (problem) return problem;
    if (pending && progress) {
      if (progress.status === "queued" && progress.attempt) return "Retry scheduled";
      const label = stages[progress.stage] ?? "Preparing document";
      return progress.total ? label + " · " + progress.completed + " of " + progress.total : label + "…";
    }
    if (failed) {
      if (chat.job?.error === "blocked") return "Blocked by the document safety check.";
      if (chat.job?.error === "invalid") return "Unable to process this file. Check the PDF and its limits.";
      if (chat.job?.operation === "visual") return "Image analysis failed. You can still read the page.";
      return chat.active_version ? "Update failed. Previous sources are available." : "Processing failed.";
    }
    if (!chat.has_passages) return chat.vision_enabled ? "Open PDF pages to analyze a scan." : "No searchable text. Open PDF pages to read.";
    if (fallback) return "The last search used keywords only.";
    return ready ? "Ready to search" : "Keyword search only";
  }

  return (
    <div className="document-status">
      <details>
        <summary title="Document details">{chat.title}</summary>
        <p>{!chat.active_version ? "Processing continues if you leave this chat." :
          (ready ? "Search by meaning and keyword" : "Local sources") + " · " +
          chat.chunk_count + " passages · " + chat.image_count + (chat.image_count === 1 ? " image" : " images")}</p>
      </details>
      <span role="status">{searchStatus()}</span>
      {(canRetry || (!chat.job && chat.has_passages && chat.configured && !ready)) && (
        <Button variant="ghost" size="sm" disabled={busy || retrying} onClick={retry}>
          {canRetry ? "Retry" : "Index document"}
        </Button>
      )}
      <Button variant="outline" size="sm" onClick={onPreview} disabled={busy || !chat.active_version}>PDF pages</Button>
      {chat.count > 0 && <Button variant="ghost" size="sm" onClick={onReview}>Evaluation</Button>}
      <Button variant="ghost" size="sm" className="delete" disabled={busy || retrying} onClick={onDelete}>
        Delete chat
      </Button>
    </div>
  );
}
