import { useState } from "react";
import { Button } from "@/components/ui/button";

type UploadProps = {
  busy: boolean;
  semantic: boolean;
  onChoose: () => void;
  onDrop: (files: FileList) => void;
};

export function Upload({ busy, semantic, onChoose, onDrop }: UploadProps) {
  const [dragging, setDragging] = useState(false);

  return (
    <section className="upload">
      <h1>Ask about a PDF</h1>
      <p>Find a passage and the page it came from.</p>
      <div
        className={dragging ? "dropzone dragging" : "dropzone"}
        onDragOver={event => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={event => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={event => {
          event.preventDefault();
          setDragging(false);
          onDrop(event.dataTransfer.files);
        }}
      >
        <div className="file-choice">
          <Button disabled={busy} onClick={onChoose}>{busy ? "Uploading…" : "Choose PDF"}</Button>
          <span>{dragging ? "Release to upload" : "or drop it here"}</span>
        </div>
        <small>PDFs up to 80 pages and 10 MB.</small>
      </div>
      <small>
        {semantic
          ? "Pinecone indexes text for search. See Help for how your data is used. Review pages before sending images to Gemini."
          : "Search uses local text. Configured AI services receive relevant passages when you ask a question."}
      </small>
    </section>
  );
}
