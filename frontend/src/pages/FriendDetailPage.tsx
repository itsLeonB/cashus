import { Activity, useEffect, useRef, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { useFriendship } from "@/hooks/useApi";
import { AvatarCircle } from "@/components/AvatarCircle";
import { AmountDisplay } from "@/components/AmountDisplay";
import { TransactionModal } from "@/components/TransactionModal";
import { AssociateProfileModal } from "@/components/AssociateProfileModal";
import { TransferMethodsModal } from "@/components/TransferMethodsModal";
import { Button } from "@/components/ui/button";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { ArrowLeft, Plus, Link2, CreditCard, Share2 } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { shareFriendProfile } from "@/utils/share";
import { useToast } from "@/hooks/use-toast";
import { FriendBalanceSection } from "@/components/FriendBalanceSection";
import { FriendSplitReminders } from "@/components/FriendSplitReminders";

export default function FriendDetailPage() {
  return <FriendDetailPageContent />;
}

function FriendDetailPageContent() {
  const { friendId, "*": subpage } = useParams<{ friendId: string; "*": string }>();
  const reminderPage = subpage === "reminders";
  const wasReminderPage = useRef(reminderPage);
  const navigate = useNavigate();
  const {
    data: friendship,
    isLoading,
    error,
    isError,
  } = useFriendship(friendId || "");
  useEffect(() => {
    if (wasReminderPage.current && !reminderPage && friendship) {
      document.querySelector<HTMLElement>("[data-reminder-inbox]")?.focus();
    }
    wasReminderPage.current = reminderPage;
  }, [reminderPage, friendship]);
  const [transactionOpen, setTransactionOpen] = useState(false);
  const [associateOpen, setAssociateOpen] = useState(false);
  const [transferMethodsOpen, setTransferMethodsOpen] = useState(false);
  const { user } = useAuth();
  const { toast } = useToast();

  const balancesPerCurrency = friendship?.balancesPerCurrency || {};
  const currencies = Object.keys(balancesPerCurrency);
  const hasMultipleCurrencies = currencies.length > 1;
  const activeCurrency = currencies[0] || user?.homeCurrency || "IDR";
  const activeBalance = balancesPerCurrency[activeCurrency];
  const balance = Number.parseFloat(activeBalance?.netBalance || "0");

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-8 w-32" />
        <Skeleton className="h-48" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  if (!friendship || (isError && error.status === 404)) {
    return (
      <div className="text-center py-16">
        <p className="text-muted-foreground">Friend not found</p>
        <Link to="/friends">
          <Button variant="link">Back to Friends</Button>
        </Link>
      </div>
    );
  }

  if (reminderPage && isError && (error.status === 401 || error.status === 403)) return <p role="alert">Could not load friendship.</p>;
  if (reminderPage) return <FriendSplitReminders key={`${friendId}:${user?.id}`} friendshipId={friendId} friendProfileId={friendship.friend.profileId} anonymous={friendship.friend.type === "ANON"} profileId={user?.id} friendshipError={isError} page />;

  return (
    <div className="space-y-6 animate-fade-up">
      {/* Back Link */}
      <Link
        to="/friends"
        className="inline-flex items-center gap-2 text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Friends
      </Link>

      {/* Friend Header */}
      <Card className="border-border/50">
        <CardContent className="@container p-4 sm:p-6">
          <div className={friendship.friend.type === "ANON" ? "grid min-w-0 grid-cols-1 items-center gap-4 @min-[22rem]:grid-cols-[minmax(0,1fr)_auto]" : "flex min-w-0 flex-wrap items-center gap-2"}>
            <div className="flex min-w-0 flex-1 basis-36 items-center gap-4">
              <AvatarCircle
                name={friendship.friend.name}
                imageUrl={friendship.friend.avatar}
                size="xl"
                className="shrink-0"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 mb-1">
                  <h1 className="min-w-0 break-words text-2xl font-display font-bold">
                    {friendship.friend.name}
                  </h1>
                  <Activity
                    mode={
                      friendship.friend.type === "ANON" ? "visible" : "hidden"
                    }
                  >
                    <Badge variant="secondary">Anonymous</Badge>
                  </Activity>
                </div>
              </div>
            </div>
            {!hasMultipleCurrencies && (
              <div className="ms-auto min-w-0 max-w-full shrink-0 justify-self-end text-right [overflow-wrap:anywhere]">
                <AmountDisplay amount={balance} currency={activeCurrency} size="lg" showLabel />
              </div>
            )}
          </div>
          <div className={friendship.friend.type === "ANON" ? "mt-6 flex flex-wrap items-center gap-4" : "mt-6 flex flex-wrap items-center justify-end gap-2"}>
            <div className={friendship.friend.type === "ANON" ? "flex min-w-0 flex-1 basis-56 flex-wrap items-center justify-end gap-2" : "flex min-w-0 flex-wrap items-center justify-end gap-2"}>
              <Activity
                mode={friendship.friend.type === "ANON" ? "visible" : "hidden"}
              >
                <Button
                  variant="outline"
                  size="sm"
                  className="min-h-11"
                  onClick={() => setAssociateOpen(true)}
                >
                  <Link2 className="h-4 w-4 mr-2" />
                  Link to Real Profile
                </Button>
              </Activity>
              <Activity
                mode={
                  friendship.friend.type === "ANON" && friendship.friend.slug
                    ? "visible"
                    : "hidden"
                }
              >
                <AlertDialog>
                  <AlertDialogTrigger asChild>
                    <Button variant="outline" size="sm" className="min-h-11">
                      <Share2 className="h-4 w-4 mr-2" />Share
                    </Button>
                  </AlertDialogTrigger>
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle>Share this profile link?</AlertDialogTitle>
                      <AlertDialogDescription>Opening this profile link can automatically link your friend’s account. The linked friend will see all remaining split reminders. Both of you will be able to remove them.</AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel>Cancel</AlertDialogCancel>
                      <AlertDialogAction
                        onClick={async () => {
                          try {
                            const result = await shareFriendProfile(
                              friendship.friend.name,
                              friendship.friend.slug,
                              balancesPerCurrency,
                            );
                            if (result === "copied") {
                              toast({ title: "Copied to clipboard" });
                            }
                            if (result === "cancelled") {
                              return;
                            }
                          } catch {
                            toast({
                              title: "Failed to share",
                              variant: "destructive",
                            });
                          }
                        }}
                      >Share profile link</AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              </Activity>
              <FriendSplitReminders key={friendId} friendshipId={friendId} friendProfileId={friendship.friend.profileId} anonymous={friendship.friend.type === "ANON"} profileId={user?.id} />
              <Activity mode={friendship.friend.type === "ANON" ? "hidden" : "visible"}>
                <Button variant="outline" aria-label="Transfer Methods" className="min-h-11 min-w-11 px-3 @min-[36rem]:px-4" onClick={() => setTransferMethodsOpen(true)}>
                  <CreditCard aria-hidden="true" />
                  <span className="hidden @min-[36rem]:inline">Transfer Methods</span>
                </Button>
              </Activity>
            </div>
            <Button className={friendship.friend.type === "ANON" ? "min-h-11 w-full sm:ms-auto sm:w-auto sm:shrink-0" : "min-h-11 min-w-11 flex-1 basis-48 whitespace-normal @min-[36rem]:ms-auto @min-[36rem]:flex-none"} onClick={() => setTransactionOpen(true)}>
              <Plus className="h-4 w-4 mr-2" aria-hidden="true" /> Record Transaction
            </Button>
          </div>
        </CardContent>
      </Card>

      <FriendBalanceSection
        balancesPerCurrency={balancesPerCurrency}
        friendName={friendship.friend.name}
        defaultCurrency={user?.homeCurrency || "IDR"}
        isLoading={isLoading}
        error={error}
        isError={isError}
        onRecordTransaction={() => setTransactionOpen(true)}
      />

      <TransactionModal
        open={transactionOpen}
        onOpenChange={setTransactionOpen}
        defaultFriendId={friendship.friend.profileId}
      />

      <AssociateProfileModal
        open={associateOpen}
        onOpenChange={setAssociateOpen}
        anonProfileId={friendship.friend.profileId}
        anonProfileName={friendship.friend.name}
        onSuccess={() => navigate(`/friends`)}
      />

      <TransferMethodsModal
        open={transferMethodsOpen}
        onOpenChange={setTransferMethodsOpen}
        profileId={friendship.friend.profileId}
        profileName={friendship.friend.name}
      />
    </div>
  );
}
