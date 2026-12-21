import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, type Citation, type Conversation } from "@/lib/api";

const methods = { keyword: "Keywords", semantic: "Pinecone", combined: "Combined", reranked: "Reranked" };
type Method = keyof typeof methods;
type Rating = { verdict: "good" | "poor"; expected_page: number | null; note: string };
type Row = {
  number: number;
  question: string;
  review: Rating | null;
  rankings: Partial<Record<Method, number[]>>;
  elapsed_ms: number | null;
  route: string;
  fallback: boolean;
};
type Evidence = {
  number: number;
  answer: string;
  citations: Citation[];
  retrieval_ms: number | null;
  expanded: boolean;
  search: string;
  request_id: string | null;
  image_page: number | null;
  attempts: { model: string; ms: number; status: string; tokens?: number }[];
  sources: { kind: string; page: number; body: string | null; location?: { row?: number; section?: string } | null }[];
};

function Comparison({ rows, selected }: { rows: Row[]; selected: Row }) {
  const labeled = rows.filter(row => row.review?.expected_page && row.rankings.reranked);
  return (
    <div className="compare">
      <h3>Where the answer came from</h3>
      <table>
        <thead><tr><th>Search</th><th>Top pages in order</th><th>Hits in top 5</th><th>MRR</th></tr></thead>
        <tbody>
          {(Object.keys(methods) as Method[]).map(method => {
            const ranks = labeled.map(row => (row.rankings[method] ?? []).indexOf(row.review!.expected_page!) + 1);
            const hits = ranks.filter(rank => rank > 0);
            const sum = hits.reduce((total, rank) => total + 1 / rank, 0);
            return (
              <tr key={method}>
                <th>{methods[method]}</th>
                <td>{selected.rankings[method]?.join(", ") || "—"}</td>
                <td>{ranks.length ? hits.length + " / " + ranks.length : "—"}</td>
                <td>{ranks.length ? (sum / ranks.length).toFixed(2) : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <small>Pages refer to this question. Scores use all questions with an expected page. MRR rewards finding that page earlier.</small>
    </div>
  );
}

type Props = { chat: Conversation; initial: number; onClose: () => void; onPage: (page: number) => void };

export function Evaluation({ chat, initial, onClose, onPage }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [number, setNumber] = useState(initial);
  const [evidence, setEvidence] = useState<Evidence>();
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const path = "/conversations/" + chat.id;
  const row = rows.find(item => item.number === number);
  const good = rows.filter(item => item.review?.verdict === "good").length;
  const poor = rows.filter(item => item.review?.verdict === "poor").length;

  useEffect(() => {
    dialog.current?.showModal();
    api<Row[]>(path + "/evaluation").then(setRows).catch(() => setError("Couldn’t load the evaluation."));
  }, [path]);

  useEffect(() => {
    let active = true;
    setEvidence(undefined);
    setNotice("");
    setError("");
    api<Evidence>(path + "/turns/" + number + "/evidence")
      .then(data => { if (active) setEvidence(data); })
      .catch(() => { if (active) setError("Couldn’t open this evidence."); });
    return () => { active = false; };
  }, [number, path]);

  async function save(form: HTMLFormElement) {
    const data = new FormData(form);
    setSaving(true);
    setNotice("");
    setError("");
    try {
      const review = await api<Rating>(path + "/turns/" + number + "/review", "PUT", {
        verdict: data.get("verdict"),
        expected_page: Number(data.get("expected")) || null,
        note: data.get("note"),
      });
      setRows(items => items.map(item => item.number === number ? { ...item, review } : item));
      setNotice("Review saved");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn’t save the review.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog ref={dialog} className="evaluation" aria-label="Evaluation" onClose={onClose}>
      <div className="panel-heading">
        <h2>Evaluation</h2>
        <Button variant="ghost" size="icon" aria-label="Close" onClick={onClose}><X aria-hidden /></Button>
      </div>
      <p>{rows.length} recent questions · {good} helpful · {poor} missed · {rows.length - good - poor} unreviewed</p>
      <select aria-label="Review question" value={number} disabled={saving} onChange={event => setNumber(Number(event.target.value))}>
        {rows.map(item => <option key={item.number} value={item.number}>{item.number}. {item.question}</option>)}
      </select>
      {error && <p role="alert">{error}</p>}
      {row && evidence?.number === number && (
        <>
          <h3>{row.question}</h3>
          <div>{evidence.answer}</div>
          <p className="trace">
            {row.route === "excerpt" ? "Original excerpt" : row.route === "insufficient" ? "Insufficient evidence" :
              row.route === "vision" ? "Gemini vision" : "Text answer"}
            {evidence.image_page && " · Sent image of page " + evidence.image_page}
            {row.fallback && " · Backup model used"}
            {evidence.expanded && " · Follow-up search"}
            {evidence.search === "fallback" && " · Vector search unavailable"}
            {row.elapsed_ms !== null && " · " + row.elapsed_ms + " ms total · " + evidence.retrieval_ms + " ms search"}
          </p>
          {evidence.attempts.map((a, i) => (
            <p key={i}>{a.model} · {a.status} · {a.ms} ms{a.tokens != null && " · " + a.tokens + " tokens"}</p>
          ))}
          {evidence.request_id && <small>Request {evidence.request_id}</small>}
          <Comparison rows={rows} selected={row} />
          <h3>Retrieved passages</h3>
          {evidence.sources.length === 0 && <p>No recorded passages.</p>}
          {evidence.sources.map((source, i) => {
            const cited = evidence.citations.filter(c => c.id === i + 1);
            return (
              <details key={i}>
                <summary>{i + 1}. Page {source.page} · {source.kind === "visual" ? "Image description" :
                  source.kind === "ocr" ? "Scanned text" : source.kind === "table" ? "Table row " + source.location?.row :
                  source.kind === "caption" ? "Caption" : "PDF text"}{cited.length > 0 && " · Cited"}</summary>
                {source.location?.section && <small>{source.location.section}</small>}
                {cited.map((line, index) => (
                  <blockquote className="my-2 border-l-2 pl-3 font-medium" key={index}>{line.quote}</blockquote>
                ))}
                <p>{source.body ?? "Source unavailable."}</p>
                <Button variant="outline" size="sm" onClick={() => onPage(source.page)}>View original page</Button>
              </details>
            );
          })}
          <form key={row.number} onSubmit={event => { event.preventDefault(); void save(event.currentTarget); }}>
            <h3>Review this answer</h3>
            <div className="rating">
              <label><input type="radio" name="verdict" value="good" defaultChecked={row.review?.verdict === "good"} required /> Helpful</label>
              <label><input type="radio" name="verdict" value="poor" defaultChecked={row.review?.verdict === "poor"} /> Missed</label>
              <label>Expected page <Input type="number" className="w-20" name="expected" min={1} max={chat.page_count} defaultValue={row.review?.expected_page ?? ""} /></label>
            </div>
            <Textarea name="note" aria-label="Review note" placeholder="What did it get right or miss?" maxLength={800} defaultValue={row.review?.note} />
            <Button type="submit" disabled={saving}>Save review</Button>
            <span role="status">{notice}</span>
          </form>
        </>
      )}
    </dialog>
  );
}
