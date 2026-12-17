import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { Inbox } from "lucide-react";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { useDeleteSplitReminder, useSendSplitReminder, useSplitReminders } from "@/hooks/useApi";
import { SplitReminderForm } from "@/components/SplitReminderForm";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { getApiErrorMessage } from "@/lib/api/errors";

export function FriendSplitReminders({ friendshipId, friendProfileId, anonymous, page = false, profileId = "" }: Readonly<{
  friendshipId: string; friendProfileId: string; anonymous: boolean; page?: boolean; profileId?: string;
}>) {
  const reminders = useSplitReminders(friendshipId, !anonymous);
  const remove = useDeleteSplitReminder(friendshipId);
  const send = useSendSplitReminder(friendshipId);
  const title = useRef<HTMLHeadingElement>(null);
  const openRemindersTitle = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (page) title.current?.focus(); }, [page]);
  const removed = remove.isSuccess || (remove.isError && remove.error.status === 404);
  useEffect(() => { if (removed) openRemindersTitle.current?.focus(); }, [removed]);
  const base = `/friends/${friendshipId}`;
  if (anonymous) return page ? <div className="flex flex-col gap-6">
    <Link to={base} className="text-muted-foreground hover:text-foreground">Back to friend</Link>
    <h1 ref={title} tabIndex={-1} className="text-2xl font-display font-bold">Ask to split a meal</h1>
    <p>Cashus cannot deliver an in-app reminder until you explicitly link the profiles.</p>
    <p>Ask in your own chat instead. The chosen chat can see the meal details below. This does not create a Cashus reminder or debt.</p>
    <SplitReminderForm key="chat" chat draftKey={JSON.stringify(["chat", profileId, friendshipId])} />
  </div> : <Button asChild variant="outline" className="min-h-11">
    <Link to={`${base}/reminders`} data-meal-request>Ask to split a meal</Link>
  </Button>;
  const count = reminders.isSuccess ? reminders.data.filter((r) => r.senderProfileId === friendProfileId).length : 0;
  if (!page) return <Button asChild variant="outline" className="relative min-h-11 min-w-11 px-3 @min-[36rem]:px-4">
    <Link to={`${base}/reminders`} aria-label={reminders.isSuccess ? `Reminders, ${count} received open` : "Reminders, count unavailable"} data-reminder-inbox>
      <Inbox aria-hidden="true" />
      <span className="hidden @min-[36rem]:inline">Reminders</span>
      {count > 0 && <span className="absolute -right-1 -top-1 rounded-full bg-destructive px-1.5 text-xs text-destructive-foreground @min-[36rem]:static @min-[36rem]:ml-1">{count}</span>}
    </Link>
  </Button>;
  return <div className="space-y-6">
    <Link to={base} className="text-muted-foreground hover:text-foreground">Back to friend</Link>
    <h1 ref={title} tabIndex={-1} className="text-2xl font-display font-bold">Split reminders</h1>
    <p>Ask the friend who paid to record and split a shared expense. This does not create a debt.</p>
    <Card><CardContent className="space-y-4 pt-6">
      <SplitReminderForm key="in-app" draftKey={JSON.stringify([profileId, friendshipId])} onSend={async (data) => { await send.mutateAsync(data); }} />
      <h2 ref={openRemindersTitle} tabIndex={-1} className="font-semibold">Open reminders</h2>
      {remove.isError && <p role="alert">{remove.error.status === 404
        ? "This reminder is no longer available."
        : getApiErrorMessage(remove.error, "Could not remove reminder. Try again.")}</p>}
      {reminders.isPending && <p role="status">Loading reminders…</p>}
      {reminders.isError ? <div role="alert">
        <p>{getApiErrorMessage(reminders.error, "Could not load reminders.")}</p>
        <Button variant="outline" onClick={() => void reminders.refetch()}>Retry loading reminders</Button>
      </div> : reminders.data?.length === 0 ? <p>No open reminders.</p> : <ul className="space-y-3">
        {reminders.data?.map((reminder) => <li key={reminder.id} className="rounded-md border p-3">
          <p>{reminder.senderProfileId === friendProfileId ? "Sent by your friend · You paid" : "Sent by you · Your friend paid"}</p>
          <p className="break-words">{reminder.description}</p>
          {reminder.mealDate && <p>Meal date: <time dateTime={reminder.mealDate}>{new Date(reminder.mealDate).toLocaleDateString()}</time></p>}
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline" aria-disabled={remove.isPending} onClick={(event) => { if (remove.isPending) event.preventDefault(); }}>Mark as done</Button>
            </AlertDialogTrigger>
            {remove.isPending && remove.variables === reminder.id && <p role="status">Removing reminder…</p>}
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle className="break-words">Mark “{reminder.description}” as done?</AlertDialogTitle>
                <AlertDialogDescription>This removes the reminder for both of you. You can’t undo this.</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction onClick={() => remove.mutate(reminder.id)}>Mark as done</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </li>)}
      </ul>}
    </CardContent></Card>
  </div>;
}
