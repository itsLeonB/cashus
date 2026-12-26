import { sortByCreatedAtAsc } from "../utils";
import { apiClient } from "./client";
import {
  GroupExpenseResponse,
  CreateGroupExpenseRequest,
  UpdateExpenseDateRequest,
  NewExpenseItemRequest,
  NewOtherFeeRequest,
  ExpenseBillResponse,
  FeeCalculationMethodInfo,
  ExpenseParticipantsRequest,
  UpdateExpenseItemRequest,
  UpdateOtherFeeRequest,
  SyncItemParticipantsRequest,
  ExpenseConfirmationResponse,
  PresignedExpenseBillResponse,
  OtherFeeResponse,
} from "./types";

export const groupExpensesApi = {
  getAll: (status?: string, ownership?: string) => {
    const params = new URLSearchParams();
    if (status) params.append("status", status);
    if (ownership) params.append("ownership", ownership);
    const query = params.toString() ? `?${params.toString()}` : "";
    return apiClient.get<GroupExpenseResponse[]>(`/group-expenses${query}`);
  },

  getRecent: () =>
    apiClient.get<GroupExpenseResponse[]>("/group-expenses/recent"),

  getById: async (expenseId: string) => {
    const data = await apiClient.get<GroupExpenseResponse>(
      `/group-expenses/${expenseId}`,
    );
    return {
      ...data,
      items: sortByCreatedAtAsc(data.items ?? []),
    };
  },

  createDraft(data: CreateGroupExpenseRequest) {
    return apiClient.post<GroupExpenseResponse>("/group-expenses", data);
  },

  updateExpenseDate: (expenseId: string, data: UpdateExpenseDateRequest) =>
    apiClient.put<void>(`/group-expenses/${expenseId}/expense-date`, data),

  uploadBill: (expenseId: string, file: File) => {
    const formData = new FormData();
    formData.append("bill", file);
    return apiClient.uploadFile<ExpenseBillResponse>(
      `/group-expenses/${expenseId}/bills`,
      formData,
    );
  },

  triggerBillParsing: (expenseId: string, billId: string) =>
    apiClient.put(`/group-expenses/${expenseId}/bills/${billId}`, null),

  getUploadUrl: (expenseId: string, file: File) => {
    return apiClient.post<PresignedExpenseBillResponse>(
      `/group-expenses/${expenseId}/bills`,
      { fileName: file.name },
    );
  },

  notifyPresignedUploaded: (expenseId: string, billId: string) =>
    apiClient.put(`/group-expenses/${expenseId}/bills/${billId}`, null),

  delete: (expenseId: string) =>
    apiClient.delete(`/group-expenses/${expenseId}`),

  addItem: (groupExpenseId: string, data: NewExpenseItemRequest) =>
    apiClient.post(`/group-expenses/${groupExpenseId}/items`, {
      name: data.name,
      amount: data.amount,
      quantity: data.quantity,
    }),

  updateItem: (
    groupExpenseId: string,
    itemId: string,
    data: UpdateExpenseItemRequest,
  ) =>
    apiClient.put(`/group-expenses/${groupExpenseId}/items/${itemId}`, {
      name: data.name,
      amount: data.amount,
      quantity: data.quantity,
    }),

  removeItem: (groupExpenseId: string, itemId: string) =>
    apiClient.delete(`/group-expenses/${groupExpenseId}/items/${itemId}`),

  syncItemParticipants: (
    expenseId: string,
    itemId: string,
    data: SyncItemParticipantsRequest,
  ) =>
    apiClient.put(
      `/group-expenses/${expenseId}/items/${itemId}/participants`,
      data,
    ),

  addFee: (groupExpenseId: string, data: NewOtherFeeRequest) =>
    apiClient.post<OtherFeeResponse>(`/group-expenses/${groupExpenseId}/fees`, {
      name: data.name,
      amount: data.amount,
      calculationMethod: data.calculationMethod,
    }),

  updateFee: (
    groupExpenseId: string,
    feeId: string,
    data: UpdateOtherFeeRequest,
  ) =>
    apiClient.put<OtherFeeResponse>(
      `/group-expenses/${groupExpenseId}/fees/${feeId}`,
      {
        name: data.name,
        amount: data.amount,
        calculationMethod: data.calculationMethod,
      },
    ),

  removeFee: (groupExpenseId: string, feeId: string) =>
    apiClient.delete(`/group-expenses/${groupExpenseId}/fees/${feeId}`),

  confirm: (groupExpenseId: string, dryRun: boolean) => {
    const query = dryRun ? "?dry-run=true" : "";
    return apiClient.patch<ExpenseConfirmationResponse>(
      `/group-expenses/${groupExpenseId}/confirmed${query}`,
    );
  },

  getCalculationMethods: () =>
    apiClient.get<FeeCalculationMethodInfo[]>(
      "/group-expenses/fee-calculation-methods",
    ),

  syncParticipants: (expenseId: string, data: ExpenseParticipantsRequest) => {
    return apiClient.put(`/group-expenses/${expenseId}/participants`, {
      participantProfileIds: data.participantProfileIds,
      proxyByProfileIds: data.proxyByProfileIds,
      payerProfileId: data.payerProfileId,
    });
  },
};
