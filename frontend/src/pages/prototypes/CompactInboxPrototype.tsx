// Throwaway: compare three compact dashboard and friend headers with fixture data.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Inbox, ChevronLeft, ChevronRight, Plus } from "lucide-react";
import config from "@/config/config";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";

export function receivedOpen<T extends { direction: string; status: string }>(items: readonly T[]) {
  return items.filter((item) => item.direction === "received" && item.status === "open");
}
const initialReminders = () => [{ id: 1, description: "Dinner", direction: "received", status: "open" }, { id: 2, description: "Museum tickets", direction: "received", status: "open" }, { id: 3, description: "Coffee", direction: "sent", status: "open" }];

const variants = ["A", "B", "C"] as const;
type Variant = (typeof variants)[number];
export function prototypeVariant(dev: boolean, value: string | null): Variant | null {
  return dev ? variants.find((item) => item === value) ?? null : null;
}

export function PrototypeGate({ page, children }: Readonly<{ page: "dashboard" | "friend"; children: ReactNode }>) {
  const [params] = useSearchParams();
  const variant = prototypeVariant(config.DEV, params.get("variant"));
  return variant ? <Prototype page={page} variant={variant} /> : children;
}

function Prototype({ page, variant }: Readonly<{ page: "dashboard" | "friend"; variant: Variant }>) {
  const [params, setParams] = useSearchParams();
  const [panel, setPanel] = useState("");
  const [view, setView] = useState(false);
  const [draft, setDraft] = useState("");
  const [scenario, setScenario] = useState("incoming");
  const [longName, setLongName] = useState(false);
  const [multiple, setMultiple] = useState(false);
  const [sent, setSent] = useState(false);
  const [items, setItems] = useState(initialReminders);
  const [date, setDate] = useState("");
  const invoker = useRef<HTMLElement | null>(null);
  const inboxRef = useRef<HTMLButtonElement>(null);
  const received = scenario === "incoming" ? receivedOpen(items) : [];
  const count = received.length;
  const friend = page === "friend";
  const anonymous = scenario === "anonymous";
  function cycle(direction: number) {
    const next = new URLSearchParams(params);
    next.set("variant", variants[(variants.indexOf(variant) + direction + variants.length) % variants.length]);
    setParams(next, { replace: true });
    setPanel(""); setView(false);
  }
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target;
      if (!(target instanceof HTMLElement) || target.matches("input, textarea, select, [contenteditable], [contenteditable] *") || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault(); cycle(event.key === "ArrowLeft" ? -1 : 1);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const button = (label: string, primary = false) => <Button className="min-h-11" variant={primary ? "default" : "outline"} onClick={(event) => { invoker.current = event.currentTarget; setPanel(label); }}>{primary && <Plus className="mr-2 h-4 w-4" />}{label}</Button>;
  const inbox = !(friend && anonymous) && <Button ref={inboxRef} className="min-h-11" variant="outline" aria-label={`Reminders, ${count} received open`} onClick={(event) => { invoker.current = event.currentTarget; if (variant === "C") setView(true); else setPanel("Reminders"); }}><Inbox aria-hidden="true" className="h-4 w-4" />{count > 0 && <span aria-hidden="true" className="ml-2 rounded-full bg-red-600 px-2 text-white">{count}</span>}</Button>;
  const reminderContent = <div className="space-y-4"><p className="text-sm text-muted-foreground">Fixture data only. Changes reset on reload. A split reminder asks the payer to record and split a shared expense; it does not create a debt.</p>{scenario === "loading" ? <p>Loading reminders…</p> : scenario === "error" ? <div><p>Could not load reminders.</p><Button variant="outline" onClick={() => setScenario("incoming")}>Retry</Button></div> : <><h3 className="font-semibold">Received</h3>{received.length ? received.map((item) => <div key={item.id} className="rounded-lg border p-4">{item.description} · Open<div className="mt-2 flex flex-wrap gap-2"><Button className="min-h-11" variant="outline" onClick={(event) => { if (view) invoker.current = event.currentTarget; setPanel("Record and split"); }}>Record and split</Button><Button className="min-h-11" variant="outline" onClick={() => setItems(items.filter((entry) => entry.id !== item.id))}>Dismiss</Button></div></div>) : <p>No open received reminders.</p>}<h3 className="font-semibold">Sent</h3><p>{sent || scenario === "incoming" ? "Coffee · Open" : "No sent reminders."}</p><label className="block">New reminder<input className="mt-1 block min-h-11 w-full rounded-md border bg-background px-3" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="What is this for?" /></label><label className="block">Expense date (optional)<input type="date" className="mt-1 block min-h-11 w-full rounded-md border bg-background px-3" value={date} onChange={(e) => setDate(e.target.value)} /></label><Button className="min-h-11" onClick={() => { setSent(true); setDraft(""); setDate(""); }}>Send reminder</Button></>}</div>;
  return <div className="space-y-6 pb-[calc(6rem+env(safe-area-inset-bottom))]" style={{ containerType: "inline-size" }}>
    <div className="rounded-lg border border-dashed p-4 text-sm"><strong>Prototype controls</strong><div className="mt-2 flex flex-wrap items-center gap-4"><label>State <select className="min-h-11 rounded border bg-background px-2" value={scenario} onChange={(e) => { setScenario(e.target.value); setItems(initialReminders()); setSent(false); setPanel(""); setView(false); }}><option value="incoming">Incoming + sent</option><option value="empty">Empty</option><option value="anonymous">Anonymous</option><option value="loading">Loading</option><option value="error">Error</option></select></label><label><input type="checkbox" checked={longName} onChange={(e) => setLongName(e.target.checked)} /> Long name</label><label><input type="checkbox" checked={multiple} onChange={(e) => setMultiple(e.target.checked)} /> Multiple currencies</label></div></div>
    {view && variant === "C" ? <section className="space-y-5"><Button variant="outline" className="min-h-11" onClick={() => { setView(false); requestAnimationFrame(() => inboxRef.current?.focus()); }}>Back to {friend ? "friend" : "dashboard"}</Button><h1 className="text-2xl font-bold">Reminders</h1>{reminderContent}</section> : <>
      {friend && <p className="text-muted-foreground">← Back to Friends</p>}
      <header className={friend ? "space-y-5 rounded-xl border bg-card p-5" : "space-y-5"}>
        <div className="flex flex-wrap items-center gap-4">{friend && <div className="grid h-14 w-14 shrink-0 place-items-center rounded-full bg-primary/10 font-bold text-primary">AM</div>}<div className="min-w-0 flex-1"><h1 className="break-words text-2xl font-bold">{friend ? (longName ? "Alexandria Montgomery-Williams Fitzgerald" : "Alex Morgan") : (longName ? "Good morning, Alexandria Montgomery-Williams" : "Good morning, Alex")}</h1><p className="text-muted-foreground">{friend ? "Friends since January 2024" : "Here's your financial overview"}{anonymous && friend ? " · Anonymous" : ""}</p></div>{variant === "C" && <div>{friend ? button("Record Transaction", true) : button("New Expense", true)}</div>}</div>
        {variant === "A" && <div className="flex flex-wrap gap-2">{friend ? button("Record Transaction", true) : button("New Expense", true)}{inbox}{friend ? button("Transfer Methods") : <>{button("Record Transaction")}{button("Add Friend")}</>}{anonymous && <>{button("Link to Real Profile")}{button("Share")}</>}</div>}
        {variant === "B" && <div className="flex flex-wrap items-center gap-2">{friend ? button("Record Transaction", true) : button("New Expense", true)}{inbox}<Popover><PopoverTrigger asChild><Button variant="outline" className="min-h-11">More actions</Button></PopoverTrigger><PopoverContent align="end" collisionPadding={16} aria-label="More actions" data-prototype-actions className="grid w-max max-w-[calc(100vw-2rem)] gap-2 p-2">{friend ? button("Transfer Methods") : <>{button("Record Transaction")}{button("Add Friend")}</>}{anonymous && <>{button("Link to Real Profile")}{button("Share")}</>}</PopoverContent></Popover></div>}
        {variant === "C" && <div className="flex flex-wrap items-center gap-2">{inbox}{friend ? button("Transfer Methods") : <>{button("Record Transaction")}{button("Add Friend")}</>}{anonymous && <>{button("Link to Real Profile")}{button("Share")}</>}</div>}
      </header>
      <section className="rounded-xl border bg-card p-5"><h2 className="font-semibold">{friend ? "Your balance" : "Balance overview"}</h2>{scenario === "loading" ? <p className="mt-3">Loading balances…</p> : scenario === "error" ? <p className="mt-3">Could not load balances. Try again.</p> : <><p className="mt-3 text-2xl font-bold">IDR 118,642.86</p><p className="text-muted-foreground">You are owed{multiple && " · €42.00"}</p></>}</section>
      <section className="rounded-xl border bg-card p-5"><h2 className="font-semibold">{friend ? "Transactions" : "Recent activity"}</h2><p className="mt-3 text-muted-foreground">Dinner · $24.00</p><p className="mt-2 text-muted-foreground">Coffee · $12.00</p></section>
    </>}
    <Dialog open={!!panel} onOpenChange={(open) => { if (!open) setPanel(""); }}><DialogContent onCloseAutoFocus={(event) => { event.preventDefault(); invoker.current?.focus(); }} className={variant === "B" && panel === "Reminders" ? "left-auto right-0 top-0 h-full max-h-full overflow-y-auto w-full max-w-md translate-x-0 translate-y-0 rounded-none [&>button]:min-h-11 [&>button]:min-w-11" : "max-h-[90dvh] overflow-y-auto [&>button]:min-h-11 [&>button]:min-w-11"}><DialogTitle>{panel}</DialogTitle><DialogDescription>{panel === "Reminders" ? "Manage received and sent reminders." : "This action uses fixture data only."}</DialogDescription>{panel === "Reminders" ? reminderContent : <Button className="min-h-11" onClick={() => setPanel("")}>Done</Button>}</DialogContent></Dialog>
    <div className="fixed bottom-[max(1rem,env(safe-area-inset-bottom))] left-1/2 z-40 flex -translate-x-1/2 items-center gap-2 rounded-full bg-foreground p-1 text-background shadow-lg"><button className="grid h-11 w-11 place-items-center" aria-label="Previous variant" onClick={() => cycle(-1)}><ChevronLeft /></button><span className="whitespace-nowrap text-sm">{variant} · {variant === "A" ? "Action strip" : variant === "B" ? "Drawer" : "Task-led"}</span><button className="grid h-11 w-11 place-items-center" aria-label="Next variant" onClick={() => cycle(1)}><ChevronRight /></button></div>
  </div>;
}
