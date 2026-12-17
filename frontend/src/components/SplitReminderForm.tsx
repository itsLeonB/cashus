import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { getApiErrorMessage } from "@/lib/api/errors";
import type { SendSplitReminder } from "@/lib/api/split-reminders";

const drafts = new Map<string, { description: string; mealDate: string }>();

function localToday() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(value => String(value).padStart(2, "0")).join("-");
}

export function SplitReminderForm({ onSend, draftKey, chat = false }: Readonly<{
  draftKey?: string;
} & ({ chat: true; onSend?: never } | { chat?: false; onSend: (data: SendSplitReminder) => Promise<void> })>) {
  const [description, setDescription] = useState(() => drafts.get(draftKey ?? "")?.description ?? "");
  const [mealDate, setMealDate] = useState(() => drafts.get(draftKey ?? "")?.mealDate ?? (chat ? "" : localToday()));
  const previewVersion = useRef(0);
  const saveDraft = (description: string, mealDate: string) => {
    previewVersion.current += 1;
    if (draftKey) drafts.set(draftKey, { description, mealDate });
  };
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const [preview, setPreview] = useState("");
  const [feedback, setFeedback] = useState("");
  const previewElement = useRef<HTMLDivElement>(null);
  // Alternate identical feedback so screen readers announce retries.
  const report = (message: string, version: number) => {
    if (version === previewVersion.current) setFeedback(previous => previous === message ? `${message}\u00a0` : message);
  };
  const canShare = !!globalThis.navigator?.share;
  const submission = useRef<{ payload: string; data: SendSplitReminder } | null>(null);
  const busy = useRef(false);
  return <form aria-label={chat ? "Ask to split a meal" : "Send split reminder"} className="flex flex-col gap-3" onSubmit={async (event) => {
    event.preventDefault();
    if (busy.current) return;
    const normalized = description.replace(/\p{White_Space}+/gu, " ").trim();
    if (!normalized || [...normalized].length > 200) {
      setError("Enter a description of 1–200 characters.");
      return;
    }
    const payload = JSON.stringify({ description: normalized, mealDate });
    if (submission.current?.payload !== payload) {
      const date = mealDate ? new Date(`${mealDate}T00:00:00`) : null;
      if (date && (!Number.isFinite(date.getTime()) || date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999)) {
        setError("Choose a date within UTC years 0001–9999.");
        return;
      }
      if (!chat && !date) {
        setError("Choose a meal date.");
        return;
      }
      if (date) submission.current = { payload, data: { description: normalized, mealDate: date.toISOString() } };
    }
    if (chat) {
      previewVersion.current += 1;
      const date = mealDate ? new Date(`${mealDate}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : "";
      setPreview(`Thanks for covering ${normalized}${date ? ` on ${date}` : ""}! Can you record the meal and send me the breakdown? A reply here is fine.`);
      setError("");
      setFeedback("");
      requestAnimationFrame(() => previewElement.current?.focus());
      return;
    }
    busy.current = true;
    setPending(true);
    setError("");
    setSuccess(false);
    try {
      const submittedDraft = draftKey ? drafts.get(draftKey) : undefined;
      await onSend(submission.current.data);
      submission.current = null;
      if (draftKey && drafts.get(draftKey) === submittedDraft) drafts.delete(draftKey);
      setDescription("");
      setMealDate(localToday());
      setSuccess(true);
    } catch (cause) {
      setError(getApiErrorMessage(cause, "Could not send split reminder. Try again."));
    } finally {
      busy.current = false;
      setPending(false);
    }
  }}>
    <fieldset disabled={pending} className="flex flex-col gap-3">
      <div><Label htmlFor="split-description">Meal description</Label>
        <Input id="split-description" name="description" required value={description}
          aria-describedby="split-error" onChange={(event) => { setDescription(event.target.value); saveDraft(event.target.value, mealDate); setError(""); setPreview(""); setFeedback(""); }} /></div>
      <div><Label htmlFor="split-meal-date">Meal date{chat && " (optional)"}</Label>
        <Input id="split-meal-date" name="mealDate" type="date" required={!chat} min="0001-01-01" max="9999-12-31"
          aria-describedby="split-error" value={mealDate} onChange={(event) => { setMealDate(event.target.value); saveDraft(description, event.target.value); setError(""); setPreview(""); setFeedback(""); }} /></div>
      <Button type="submit">{chat ? "Preview message" : pending ? "Sending…" : "Send split reminder"}</Button>
    </fieldset>
    <p id="split-error" role="alert">{error}</p>
    {chat && preview && <div className="flex flex-col gap-3">
      <h2 className="font-semibold">Message preview</h2>
      <div ref={previewElement} role="region" aria-label="Message preview" tabIndex={-1} className="break-words rounded-md border p-3">{preview}</div>
      <p>Already asked? Check your chat first.</p>
      {!canShare && <p>Device sharing is unavailable. Copy the text and choose your chat.</p>}
      <div className="flex flex-wrap gap-2">
        {canShare && <Button type="button" onClick={async () => {
          const version = previewVersion.current;
          try {
            await navigator.share({ text: preview });
            report("Check your chat. Cashus cannot confirm delivery.", version);
          } catch (cause) {
            report(cause instanceof DOMException && cause.name === "AbortError"
              ? "Sharing cancelled or unavailable. Your draft is ready to copy."
              : "Could not share message. Try again or use Copy text.", version);
          }
        }}>Share message…</Button>}
        <Button type="button" variant="outline" onClick={async () => {
          const version = previewVersion.current;
          try {
            await navigator.clipboard.writeText(preview);
            report("Text copied. Paste it into your chosen chat.", version);
          } catch {
            report("Could not copy text. Try Copy text again.", version);
          }
        }}>Copy text</Button>
      </div>
    </div>}
    <p role="status">{chat ? feedback : success ? "Split reminder sent." : ""}</p>
  </form>;
}
