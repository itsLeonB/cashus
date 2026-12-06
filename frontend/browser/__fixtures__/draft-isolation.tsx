import { createRoot } from "react-dom/client";
import { useState } from "react";
import { SplitReminderForm } from "@/components/SplitReminderForm";

function DraftIsolationFixture() {
  const [profile, setProfile] = useState("profile-a");
  const [friend, setFriend] = useState("friend-a");
  const key = JSON.stringify([profile, friend]);
  return <>
    <button onClick={() => setProfile(profile === "profile-a" ? "profile-b" : "profile-a")}>Switch profile</button>
    <button onClick={() => setFriend(friend === "friend-a" ? "friend-b" : "friend-a")}>Switch friend</button>
    <SplitReminderForm key={key} draftKey={key} onSend={async () => {}} />
  </>;
}
createRoot(document.getElementById("root")!).render(<DraftIsolationFixture />);
