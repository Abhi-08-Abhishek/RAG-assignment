import { useRef } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";

export function Help({ semantic }: { semantic: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => dialog.current?.showModal()}>Help</Button>
      <dialog ref={dialog} aria-labelledby="help-title">
        <div className="panel-heading">
          <h2 id="help-title">Using Polaris</h2>
          <Button variant="ghost" size="icon" onClick={() => dialog.current?.close()} aria-label="Close" title="Close"><X aria-hidden /></Button>
        </div>
        <h3>Which files work?</h3>
        <p>Choose a PDF up to 80 pages and 10 MB. For a scan or diagram, open PDF pages, review the page and select Analyze with Gemini.</p>
        <h3>Where can I find a previous question?</h3>
        <p>Open Chats and search by filename. Each upload starts a separate conversation.</p>
        <h3>What happens to my data?</h3>
        {semantic && <p>Pinecone receives extracted text, questions and saved notes for search. Original PDFs stay in private storage.</p>}
        <p>Groq receives your question and selected passages. If Groq is temporarily unavailable, the configured backup model can receive the same text through NVIDIA. Gemini only receives pages you approve for visual analysis.</p>
        <p>Polaris checks questions, document text and saved notes locally for hidden instructions. If a safety check fails, processing stops.</p>
        <p>Deleting a chat removes access immediately. File and index cleanup runs in the background. Notes you save in Memory stay until you remove them.</p>
      </dialog>
    </>
  );
}
