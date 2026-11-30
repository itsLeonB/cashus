import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { Inbox } from "lucide-react";
import { useSendSplitReminder, useSplitReminders } from "@/hooks/useApi";
import { SplitReminderForm } from "@/components/SplitReminderForm";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { getApiErrorMessage } from "@/lib/api/errors";

export function FriendSplitReminders({ friendshipId, friendProfileId, anonymous, page = false, profileId = "" }: Readonly<{
  friendshipId: string; friendProfileId: string; anonymous: boolean; page?: boolean; profileId?: string;
}>) {
  const reminders = useSplitReminders(friendshipId, !anonymous);
  const send = useSendSplitReminder(friendshipId);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (page) title.current?.focus(); }, [page]);
  const base = `/friends/${friendshipId}`;
  if (anonymous) return page ? <div><Link to={base}>Back to friend</Link><h1 ref={title} tabIndex={-1}>Reminders unavailable</h1><p>Split reminders need a real profile.</p></div> : null;
  const count = reminders.isSuccess ? reminders.data.filter((r) => r.senderProfileId === friendProfileId && r.status === "OPEN").length : 0;
  if (!page) return <Button asChild variant="outline" size="icon" className="min-h-11 w-auto min-w-11 px-2">
    <Link to={`${base}/reminders`} aria-label={reminders.isSuccess ? `Reminder inbox, ${count} received open` : "Reminder inbox, count unavailable"} data-reminder-inbox>
      <Inbox className="h-4 w-4" aria-hidden="true" />
      {count > 0 && <span className="ml-1 rounded-full bg-destructive px-1.5 text-xs text-destructive-foreground">{count}</span>}
    </Link>
  </Button>;
  return <div className="space-y-6">
    <Link to={base} className="text-muted-foreground hover:text-foreground">Back to friend</Link>
    <h1 ref={title} tabIndex={-1} className="text-2xl font-display font-bold">Split reminders</h1>
    <p>Ask the friend who paid to record and split a shared expense. This does not create a debt.</p>
    <Card><CardContent className="space-y-4 pt-6">
      <SplitReminderForm draftKey={JSON.stringify([profileId, friendshipId])} onSend={async (data) => { await send.mutateAsync(data); }} />
      <h2 className="font-semibold">Open reminders</h2>
      {reminders.isPending && <p role="status">Loading reminders…</p>}
      {reminders.isError ? <div role="alert">
        <p>{getApiErrorMessage(reminders.error, "Could not load reminders.")}</p>
        <Button variant="outline" onClick={() => void reminders.refetch()}>Retry loading reminders</Button>
      </div> : reminders.data?.length === 0 ? <p>No open reminders.</p> : <ul className="space-y-3">
        {reminders.data?.map((reminder) => <li key={reminder.id} className="rounded-md border p-3">
          <p>{reminder.senderProfileId === friendProfileId ? "Received" : "Sent"} · {reminder.status}</p>
          <p>{reminder.description}</p>
          {reminder.mealDate && <p>Meal date: <time dateTime={reminder.mealDate}>{new Date(reminder.mealDate).toLocaleDateString()}</time></p>}
        </li>)}
      </ul>}
    </CardContent></Card>
  </div>;
}
