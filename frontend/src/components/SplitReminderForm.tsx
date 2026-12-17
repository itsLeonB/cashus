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

export function SplitReminderForm({ onSend, draftKey, privateReminder = false }: Readonly<{
  draftKey?: string;
  privateReminder?: boolean;
  onSend: (data: SendSplitReminder) => Promise<void>;
}>) {
  const [description, setDescription] = useState(() => drafts.get(draftKey ?? "")?.description ?? "");
  const [mealDate, setMealDate] = useState(() => drafts.get(draftKey ?? "")?.mealDate ?? localToday());
  const saveDraft = (description: string, mealDate: string) => {
    if (draftKey) drafts.set(draftKey, { description, mealDate });
  };
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const submission = useRef<{ payload: string; data: SendSplitReminder } | null>(null);
  const busy = useRef(false);
  return <form aria-label={privateReminder ? "Save split reminder" : "Send split reminder"} className="flex flex-col gap-3" onSubmit={async (event) => {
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
      if (!date) {
        setError("Choose a meal date.");
        return;
      }
      const [year, month, day] = mealDate.split("-").map(Number);
      if (date.getFullYear() !== year || date.getMonth() + 1 !== month || date.getDate() !== day) {
        setError("Choose a meal date that exists in your time zone.");
        return;
      }
      submission.current = { payload, data: { description: normalized, mealDate: date.toISOString() } };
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
      setError(getApiErrorMessage(cause, privateReminder ? "Could not save split reminder. Try again." : "Could not send split reminder. Try again."));
    } finally {
      busy.current = false;
      setPending(false);
    }
  }}>
    <fieldset disabled={pending} className="flex flex-col gap-3">
      <div><Label htmlFor="split-description">Meal description</Label>
        <Input id="split-description" name="description" required value={description}
          aria-describedby="split-error" onChange={(event) => { setDescription(event.target.value); saveDraft(event.target.value, mealDate); setError(""); }} /></div>
      <div><Label htmlFor="split-meal-date">Meal date</Label>
        <Input id="split-meal-date" name="mealDate" type="date" required min="0001-01-01" max="9999-12-31"
          aria-describedby="split-error" value={mealDate} onChange={(event) => { setMealDate(event.target.value); saveDraft(description, event.target.value); setError(""); }} /></div>
      <Button type="submit">{privateReminder ? pending ? "Saving…" : "Save split reminder" : pending ? "Sending…" : "Send split reminder"}</Button>
    </fieldset>
    <p id="split-error" role="alert">{error}</p>
    <p role="status">{success ? privateReminder ? "Split reminder saved privately." : "Split reminder sent." : ""}</p>
  </form>;
}
