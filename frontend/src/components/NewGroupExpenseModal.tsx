import { useEffect, useLayoutEffect, useRef, useState, type FormEventHandler } from "react";
import {
  Loader2,
  Camera,
  PenLine,
  Receipt,
  ImageIcon,
  ArrowLeft,
  Users,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ExpenseParticipantsRequest } from "@/lib/api/types";
import { useCreateDraftExpense, useSyncParticipants } from "@/hooks/useApi";
import { cn } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/contexts/AuthContext";
import { useUploadPermission } from "@/hooks/useUploadPermission";
import { getApiErrorMessage } from "@/lib/api/errors";
import { TransactionDateField } from "@/components/TransactionDateField";
import { getTodayDateString, transactionDateSchema } from "@/lib/validations/transaction";
import { ParticipantSelector } from "./ParticipantSelector";
import { ImageUploadArea } from "./ImageUploadArea";
import { CurrencySelect } from "./CurrencySelect";
import { UploadLimitInfo } from "./UploadLimitInfo";

type InputType = "upload" | "manual";
type Step = "details" | "upload" | "participants";

export type ExpensePrefill = { description: string; expenseDate?: string; payerId: string; friendId: string };

interface NewGroupExpenseModalProps {
  open: boolean;
  prefill?: ExpensePrefill;
  onCloseAutoFocus?: (event: Event) => void;
  onOpenChange: (open: boolean) => void;
}

export function NewGroupExpenseModal({
  open,
  prefill,
  onCloseAutoFocus,
  onOpenChange,
}: Readonly<NewGroupExpenseModalProps>) {
  const { user } = useAuth();
  const defaultCurrency = user?.homeCurrency || "IDR";
  const [description, setDescription] = useState(prefill?.description ?? "");
  const [expenseDate, setExpenseDate] = useState(() => prefill?.expenseDate ?? getTodayDateString());
  const [dateError, setDateError] = useState("");
  const [expenseDateSelected, setExpenseDateSelected] = useState(!!prefill?.expenseDate);
  useEffect(() => {
    if (open && !prefill) {
      setExpenseDate(getTodayDateString());
      setExpenseDateSelected(false);
    }
  }, [open, prefill]);
  const [currency, setCurrency] = useState<string>(defaultCurrency);
  const [inputType, setInputType] = useState<InputType>(prefill ? "manual" : "upload");
  const [step, setStep] = useState<Step>("details");
  const [expenseId, setExpenseId] = useState<string | null>(null);

  // A reminder save must fail rather than queue writes after the dialog closes.
  const networkMode = prefill ? "always" : "online";
  const createDraft = useCreateDraftExpense(networkMode);
  const syncParticipants = useSyncParticipants(networkMode);
  const [offline, setOffline] = useState(false);
  const [unknownDraft, setUnknownDraft] = useState(false);
  const submitting = useRef(false);
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const pending = createDraft.isPending || syncParticipants.isPending;
  const navigate = useNavigate();
  const { toast } = useToast();
  const uploadPermission = useUploadPermission();
  const uploadBlocked = inputType === "upload" && !uploadPermission.isLoading && !uploadPermission.canUpload;

  const resetModal = () => {
    setDescription("");
    setCurrency(defaultCurrency);
    setInputType("upload");
    setStep("details");
    setExpenseId(null);
  };

  const handleOpenChange = (open: boolean) => {
    if (submitting.current) return;
    if (!open) {
      resetModal();
    }
    onOpenChange(open);
  };

  const createExpense = async () => {
    try {
      const expense = await createDraft.mutateAsync({
        description,
        currency,
        expenseDate: expenseDateSelected ? expenseDate : undefined,
      }, {
        onError: error => {
          const status = error?.status;
          if (prefill && (!status || status === 408 || status >= 500)) {
            setUnknownDraft(true);
            return;
          }
          toast({
            variant: "destructive",
            title: "Failed to create expense",
            description: getApiErrorMessage(error),
          });
        },
      });
      if (prefill && !expense?.id) {
        if (mounted.current) setUnknownDraft(true);
        return null;
      }
      if (mounted.current) setExpenseId(expense.id);
      return expense.id;
    } catch {
      return null;
    }
  };

  const createWithParticipants = async (data: ExpenseParticipantsRequest) => {
    if (submitting.current || unknownDraft) return;
    if (!navigator.onLine) {
      setOffline(true);
      return;
    }
    setOffline(false);
    submitting.current = true;
    try {
      // Retry participant errors on the draft we just created.
      const id = expenseId ?? await createExpense();
      if (!id) return;
      if (!navigator.onLine) {
        if (mounted.current) setOffline(true);
        return;
      }
      await syncParticipants.mutateAsync({ expenseId: id, data }, {
        onError: error => toast({
          variant: "destructive",
          title: "Failed to update participants",
          description: getApiErrorMessage(error),
        }),
      });
      if (!mounted.current) return;
      if (inputType === "upload") setStep("upload");
      else navigate(`/expenses/${id}`);
    } catch {
      // Keep the draft ID and selection for another attempt.
    } finally {
      submitting.current = false;
    }
  };

  const handleDetailsSubmit: FormEventHandler<HTMLFormElement> = async (
    e,
  ) => {
    e.preventDefault();

    if (!currency) {
      toast({
        variant: "destructive",
        title: "Currency is required",
        description: "Please select a currency for this expense.",
      });
      return;
    }

    if (prefill) {
      if (!transactionDateSchema.safeParse(expenseDate).success) {
        setDateError(`Choose a valid expense date on or before ${getTodayDateString()} (UTC).`);
        return;
      }
      setStep("participants");
    } else if (await createExpense() && mounted.current) {
      setStep(inputType === "upload" ? "upload" : "participants");
    }
  };

  const finishUpload = () => {
    if (!mounted.current) return;
    if (prefill) navigate(`/expenses/${expenseId}`);
    else setStep("participants");
  };

  const handleParticipantsSuccess = () => {
    handleOpenChange(false);
    if (expenseId) navigate(`/expenses/${expenseId}`);
  };

  const handleSkipParticipants = () => {
    if (expenseId) {
      handleOpenChange(false);
      navigate(`/expenses/${expenseId}`);
    }
  };

  const getStepTitle = () => {
    switch (step) {
      case "details":
        return "New Group Expense";
      case "upload":
        return "Upload Bill";
      case "participants":
        return "Add Participants";
    }
  };

  const getStepIcon = () => {
    switch (step) {
      case "details":
        return <Receipt className="h-5 w-5 text-primary" />;
      case "upload":
        return <ImageIcon className="h-5 w-5 text-primary" />;
      case "participants":
        return <Users className="h-5 w-5 text-primary" />;
    }
  };

  const handleBack = () => {
    if (step === "upload") {
      setStep("details");
    } else if (step === "participants") {
      if (!prefill && inputType === "upload") {
        setStep("upload");
      } else {
        setStep("details");
      }
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        <DialogHeader>
          <DialogTitle className="font-display flex items-center gap-2">
            {step !== "details" && !(prefill && (expenseId || unknownDraft)) && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-6 w-6 mr-1"
                aria-label="Back"
                disabled={pending}
                onClick={handleBack}
              >
                <ArrowLeft className="h-4 w-4" />
              </Button>
            )}
            {getStepIcon()}
            {getStepTitle()}
          </DialogTitle>
        </DialogHeader>

        {step === "details" && (
          <form onSubmit={handleDetailsSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="description">Description (optional)</Label>
              <Input
                id="description"
                placeholder="e.g., Dinner at restaurant"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="currency">
                Currency <span className="text-destructive">*</span>
              </Label>
              <CurrencySelect
                id="currency"
                value={currency}
                onChange={setCurrency}
              />
            </div>

            <div className="flex flex-col gap-2">
              <Label htmlFor="new-expense-date">Expense date</Label>
              <TransactionDateField
                id="new-expense-date"
                required
                disabled={createDraft.isPending}
                value={expenseDate}
                onChange={(value) => {
                  setDateError("");
                  setExpenseDate(value);
                  setExpenseDateSelected(true);
                }}
              />
              {dateError && <p role="alert" className="text-sm text-destructive">{dateError}</p>}
            </div>

            <div className="space-y-2">
              <Label>Input Method</Label>
              <div className="grid grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setInputType("upload")}
                  className={cn(
                    "flex flex-col items-center gap-2 p-4 rounded-lg border-2 transition-all",
                    inputType === "upload"
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-muted/30 text-muted-foreground hover:border-primary/50 hover:bg-muted/50",
                  )}
                >
                  <Camera className="h-6 w-6" />
                  <span className="text-sm font-medium">Upload Bill</span>
                </button>
                <button
                  type="button"
                  onClick={() => setInputType("manual")}
                  className={cn(
                    "flex flex-col items-center gap-2 p-4 rounded-lg border-2 transition-all",
                    inputType === "manual"
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-muted/30 text-muted-foreground hover:border-primary/50 hover:bg-muted/50",
                  )}
                >
                  <PenLine className="h-6 w-6" />
                  <span className="text-sm font-medium">Manual Input</span>
                </button>
              </div>
            </div>

            {inputType === "upload" && (
              <UploadLimitInfo permission={uploadPermission} />
            )}

            <Button
              type="submit"
              className="w-full"
              disabled={createDraft.isPending || uploadBlocked || !currency}
            >
              {createDraft.isPending && (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              )}
              {!prefill && inputType === "upload"
                ? "Next: Upload Bill"
                : "Next: Add Participants"}
            </Button>
          </form>
        )}

        {step === "upload" && (
          <div className="space-y-4">
            <div className="space-y-2">
              <Label>Bill Image</Label>
              <ImageUploadArea
                expenseId={expenseId || undefined}
                onUploadSuccess={finishUpload}
              />
            </div>

            <Button
              type="button"
              variant="outline"
              className="w-full"
              onClick={finishUpload}
            >
              Skip
            </Button>
          </div>
        )}

        {unknownDraft && (
          <p role="alert">We couldn’t confirm the save. Check Drafts in Expenses before starting another bill.</p>
        )}
        {offline && step === "participants" && (
          <p role="alert">You’re offline. Reconnect and try again, or close this form.</p>
        )}
        {/* Keep the selection mounted when going back to edit details. */}
        {prefill ? (
          <fieldset hidden={step !== "participants"} disabled={pending || unknownDraft} inert={pending} className="space-y-3">
            <legend className="text-sm font-medium">Select Participants</legend>
            <ParticipantSelector
              initialParticipantIds={[prefill.payerId, prefill.friendId]}
              currentPayerId={prefill.payerId}
              onCreate={createWithParticipants}
              submitLabel={expenseId ? "Save participants" : "Create expense"}
            />
          </fieldset>
        ) : step === "participants" && (
          <div className="space-y-3">
            <Label>Select Participants</Label>
            <ParticipantSelector
              expenseId={expenseId || undefined}
              onSuccess={handleParticipantsSuccess}
              showSkip
              onSkip={handleSkipParticipants}
              submitLabel="Continue"
            />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
