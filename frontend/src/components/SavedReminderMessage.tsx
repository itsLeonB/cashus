import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import type { SplitReminder } from "@/lib/api/types";

export function SavedReminderMessage({ reminder }: Readonly<{ reminder: SplitReminder }>) {
  const [feedback, setFeedback] = useState("");
  const previewElement = useRef<HTMLDivElement>(null);
  const previewVersion = useRef(0);
  const date = reminder.mealDate ? new Date(reminder.mealDate).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "";
  const preview = `Thanks for covering ${reminder.description}${date ? ` on ${date}` : ""}! Can you record the meal and send me the breakdown? A reply here is fine.`;
  const canShare = !!globalThis.navigator?.share;
  // Alternate identical feedback so screen readers announce retries.
  const report = (message: string, version: number) => {
    if (version === previewVersion.current) setFeedback(previous => previous === message ? `${message}\u00a0` : message);
  };
  return <Dialog onOpenChange={() => { previewVersion.current += 1; setFeedback(""); }}>
    <DialogTrigger asChild><Button variant="outline">Preview message</Button></DialogTrigger>
    <DialogContent onOpenAutoFocus={event => { event.preventDefault(); previewElement.current?.focus(); }}>
      <DialogHeader>
        <DialogTitle>Message preview</DialogTitle>
        <DialogDescription>Only this meal text goes to your chosen chat. Your reminder stays saved. Sharing does not link profiles.</DialogDescription>
      </DialogHeader>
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
              ? "Sharing cancelled or unavailable. Your saved reminder is ready to copy."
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
      <p role="status">{feedback}</p>
    </DialogContent>
  </Dialog>;
}
