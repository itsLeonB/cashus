import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Inbox } from "lucide-react";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { useDeleteSplitReminder, useSendSplitReminder, useSplitReminders } from "@/hooks/useApi";
import { SplitReminderForm } from "@/components/SplitReminderForm";
import { SavedReminderMessage } from "@/components/SavedReminderMessage";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { NewGroupExpenseModal, type ExpensePrefill } from "@/components/NewGroupExpenseModal";
import { formatTransactionDateValue } from "@/lib/validations/transaction";
import { getApiErrorMessage } from "@/lib/api/errors";
import type { SplitReminder } from "@/lib/api/types";

export function FriendSplitReminders({ friendshipId, friendProfileId, anonymous, page = false, profileId = "", friendshipError = false }: Readonly<{
  friendshipId: string; friendProfileId: string; anonymous: boolean; page?: boolean; profileId?: string; friendshipError?: boolean;
}>) {
  const [prefill, setPrefill] = useState<ExpensePrefill | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const reminders = useSplitReminders(friendshipId);
  const remove = useDeleteSplitReminder(friendshipId);
  const send = useSendSplitReminder(friendshipId);
  const title = useRef<HTMLHeadingElement>(null);
  const openRemindersTitle = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (page) title.current?.focus(); }, [page]);
  const removed = remove.isSuccess || (remove.isError && remove.error.status === 404);
  useEffect(() => { if (removed) openRemindersTitle.current?.focus(); }, [removed]);
  const base = `/friends/${friendshipId}`;
  const count = reminders.isSuccess ? reminders.data.filter((r) => r.senderProfileId === friendProfileId).length : 0;
  const canAddBill = (item: SplitReminder) => !anonymous && !!profileId &&
    item.recipientProfileId === profileId && item.senderProfileId === friendProfileId && item.friendshipId === friendshipId;
  if (!page) return <Button asChild variant="outline" className="relative min-h-11 min-w-11 px-3 @min-[36rem]:px-4">
    <Link to={`${base}/reminders`} aria-label={reminders.isSuccess ? `Reminders, ${count} received open` : "Reminders, count unavailable"} data-reminder-inbox>
      <Inbox aria-hidden="true" />
      <span className="hidden @min-[36rem]:inline">Reminders</span>
      {count > 0 && <span aria-hidden="true" className="absolute -right-1 -top-1 size-2 rounded-full bg-destructive" />}
    </Link>
  </Button>;
  return <div className="space-y-6">
    <Link to={base} className="text-muted-foreground hover:text-foreground">Back to friend</Link>
    <h1 ref={title} tabIndex={-1} className="text-2xl font-display font-bold">Split reminders</h1>
    {friendshipError ? <p role="alert">Could not load friendship.</p> : <>
    <p>{anonymous ? "Save a private reminder about a meal your friend paid for. Only you can see it until you link profiles. Sharing a meal message is optional. This does not create a debt." : "Ask the friend who paid to record and split a shared expense. This does not create a debt."}</p>
    <Card><CardContent className="space-y-4 pt-6">
      <SplitReminderForm key={anonymous ? "private" : "in-app"} privateReminder={anonymous} draftKey={JSON.stringify([anonymous ? "private" : "in-app", profileId, friendshipId])} onSend={async (data) => { await send.mutateAsync(data); }} />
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
          <p>{anonymous ? "Private · Only you can see this reminder" : reminder.senderProfileId === friendProfileId ? "Sent by your friend · You paid" : "Sent by you · Your friend paid"}</p>
          <p className="break-words">{reminder.description}</p>
          {reminder.mealDate && <p>Meal date: <time dateTime={reminder.mealDate}>{new Date(reminder.mealDate).toLocaleDateString()}</time></p>}
          {anonymous && <SavedReminderMessage reminder={reminder} />}
          {reminders.isFetchedAfterMount && canAddBill(reminder) && (
            <Button className="mr-2" disabled={reminders.fetchStatus !== "idle" || remove.isPending}
              onClick={async event => {
                const button = event.currentTarget;
                const fresh = await reminders.refetch();
                if (!button.isConnected || !fresh.isSuccess || fresh.fetchStatus !== "idle") return;
                const item = fresh.data.find(row => row.id === reminder.id);
                if (!item || !canAddBill(item)) return;
                trigger.current = button;
                setPrefill({
                  description: item.description,
                  expenseDate: item.mealDate ? formatTransactionDateValue(new Date(item.mealDate)) : undefined,
                  payerId: item.recipientProfileId,
                  friendId: item.senderProfileId,
                });
              }}>Add bill</Button>
          )}
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="outline" aria-disabled={remove.isPending} onClick={(event) => { if (remove.isPending) event.preventDefault(); }}>Mark as done</Button>
            </AlertDialogTrigger>
            {remove.isPending && remove.variables === reminder.id && <p role="status">Removing reminder…</p>}
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle className="break-words">Mark “{reminder.description}” as done?</AlertDialogTitle>
                <AlertDialogDescription>{anonymous ? "This permanently removes your private reminder. Only your list changes. You can’t undo this." : "This removes the reminder for both of you. You can’t undo this."}</AlertDialogDescription>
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
    </>}
    {prefill && <NewGroupExpenseModal open prefill={prefill}
      onOpenChange={open => { if (!open) setPrefill(null); }}
      onCloseAutoFocus={event => {
        event.preventDefault();
        const button = trigger.current;
        (button?.isConnected && !button.disabled ? button : openRemindersTitle.current)?.focus();
      }}
    />}
  </div>;
}
