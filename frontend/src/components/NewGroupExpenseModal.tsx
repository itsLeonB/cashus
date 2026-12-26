import { useEffect, useRef, useState, type FormEventHandler } from "react";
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
import { getTodayDateString } from "@/lib/validations/transaction";
import { ParticipantSelector } from "./ParticipantSelector";
import { ImageUploadArea } from "./ImageUploadArea";
import { CurrencySelect } from "./CurrencySelect";
import { UploadLimitInfo } from "./UploadLimitInfo";

type InputType = "upload" | "manual";
type Step = "details" | "upload" | "participants";

interface NewGroupExpenseModalProps {
  open: boolean;
  prefill?: { description: string; expenseDate?: string; payerId: string; friendId: string };
  onOpenChange: (open: boolean) => void;
}

export function NewGroupExpenseModal({
  open,
  prefill,
  onOpenChange,
}: Readonly<NewGroupExpenseModalProps>) {
  const { user } = useAuth();
  const defaultCurrency = user?.homeCurrency || "IDR";
  const [description, setDescription] = useState(prefill?.description ?? "");
  const [expenseDate, setExpenseDate] = useState(() => prefill?.expenseDate ?? getTodayDateString());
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

  const createDraft = useCreateDraftExpense();
  const syncParticipants = useSyncParticipants();
  const submitting = useRef(false);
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
      });
      setExpenseId(expense.id);
      return expense.id;
    } catch (error) {
      toast({
        variant: "destructive",
        title: "Failed to create expense",
        description: getApiErrorMessage(error),
      });
      return null;
    }
  };

  const createWithParticipants = async (data: ExpenseParticipantsRequest) => {
    if (submitting.current) return;
    submitting.current = true;
    try {
      // Retry participant errors on the draft we just created.
      const id = expenseId ?? await createExpense();
      if (!id) return;
      await syncParticipants.mutateAsync({ expenseId: id, data });
      if (inputType === "upload") setStep("upload");
      else navigate(`/expenses/${id}`);
    } catch (error) {
      toast({ variant: "destructive", title: "Failed to update participants", description: getApiErrorMessage(error) });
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
      setStep("participants");
    } else if (await createExpense()) {
      setStep(inputType === "upload" ? "upload" : "participants");
    }
  };

  const finishUpload = () => {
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
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="font-display flex items-center gap-2">
            {step !== "details" && !(prefill && expenseId) && (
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
                  setExpenseDate(value);
                  setExpenseDateSelected(true);
                }}
              />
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

        {/* Keep the selection mounted when going back to edit details. */}
        {prefill ? (
          <fieldset hidden={step !== "participants"} disabled={pending} inert={pending} className="space-y-3">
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
