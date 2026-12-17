import { Link, Navigate, useParams } from "react-router-dom";
import { useSplitReminder } from "@/hooks/useApi";
import { getApiErrorMessage } from "@/lib/api/errors";

export default function SplitReminderPage() {
  const { reminderId } = useParams();
  const reminder = useSplitReminder(reminderId);
  if (reminder.isPending || reminder.isFetching || reminder.isPaused) return <p role="status">Loading reminder…</p>;
  if (reminder.isError) {
    const { error } = reminder;
    return <div>
      <p role="alert">{error.status === 404 ? "This reminder is no longer available." : getApiErrorMessage(error)}</p>
      <Link to="/friends">Back to friends</Link>
    </div>;
  }
  return <Navigate replace to={`/friends/${reminder.data.friendshipId}/reminders`} />;
}
