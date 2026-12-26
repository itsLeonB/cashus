package handler

import (
	"context"
	"encoding/json"
	"net/http"

	"github.com/itsLeonB/ungerr"

	"github.com/google/uuid"
	httpapi "github.com/itsLeonB/cashback/internal/adapters/http/huma"
	"github.com/itsLeonB/cashback/internal/domain/dto"
	"github.com/itsLeonB/cashback/internal/domain/entity/expenses"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/endpoint"
)

type groupExpenseHandler struct {
	groupExpenseService service.GroupExpenseService
}

func newGroupExpenseHandler(
	groupExpenseService service.GroupExpenseService,
) *groupExpenseHandler {
	return &groupExpenseHandler{
		groupExpenseService,
	}
}

// Huma treats null as omission for optional fields. Only omission defaults to today.
type optionalExpenseDate string

func (d *optionalExpenseDate) UnmarshalJSON(data []byte) error {
	if string(data) == "null" {
		return ungerr.ValidationError("expenseDate must be a date")
	}
	if err := json.Unmarshal(data, (*string)(d)); err != nil {
		return ungerr.Wrap(err, "decode expense date")
	}
	return nil
}

type CreateGroupExpenseDraftInput struct {
	httpapi.AuthInput
	Body struct {
		ExpenseDate optionalExpenseDate `json:"expenseDate,omitempty" format:"date"`
		Description string              `json:"description,omitempty"`
		Currency    string              `json:"currency" minLength:"3" maxLength:"3"`
	}
}

type UpdateGroupExpenseDateInput struct {
	httpapi.AuthInput
	GroupExpenseID uuid.UUID `path:"groupExpenseID"`
	Body           struct {
		ExpenseDate string `json:"expenseDate" format:"date"`
	}
}

type GetAllGroupExpensesInput struct {
	httpapi.AuthInput
	Status    expenses.ExpenseStatus    `query:"status"`
	Ownership expenses.ExpenseOwnership `query:"ownership"`
}

type GetGroupExpenseDetailsInput struct {
	httpapi.AuthInput
	GroupExpenseID uuid.UUID `path:"groupExpenseID"`
}

type ConfirmGroupExpenseDraftInput struct {
	httpapi.AuthInput
	GroupExpenseID uuid.UUID `path:"groupExpenseID"`
	DryRun         bool      `query:"dry-run"`
}

type GetRecentGroupExpensesInput struct {
	httpapi.AuthInput
}

type DeleteGroupExpenseInput struct {
	httpapi.AuthInput
	GroupExpenseID uuid.UUID `path:"groupExpenseID"`
}

type SyncGroupExpenseParticipantsInput struct {
	httpapi.AuthInput
	GroupExpenseID uuid.UUID `path:"groupExpenseID"`
	Body           struct {
		// ParticipantProfileIDs' uniqueItems (CASH-16) covers
		// GroupExpenseService.validateAndGetParticipants's "duplicate
		// participant profile IDs given" check, which this Input's field is
		// this service method's only caller for - see that method's comment.
		ParticipantProfileIDs []uuid.UUID             `json:"participantProfileIds" minItems:"1" uniqueItems:"true"`
		ProxyByProfileIDs     map[uuid.UUID]uuid.UUID `json:"proxyByProfileIds,omitempty"`
		PayerProfileID        uuid.UUID               `json:"payerProfileId"`
	}
}

// Routes returns every route groupExpenseHandler exposes via
// endpoint.Endpoint / endpoint.NoBodyEndpoint, for registration via
// endpoint.RegisterAll.
func (geh *groupExpenseHandler) createGroupExpenseDraft(ctx context.Context, in CreateGroupExpenseDraftInput) (dto.GroupExpenseResponse, error) {
	request := dto.NewDraftRequest{
		UserProfileID: in.ProfileID,
		Description:   in.Body.Description,
		ExpenseDate:   string(in.Body.ExpenseDate),
		Currency:      in.Body.Currency,
	}

	return geh.groupExpenseService.CreateDraft(ctx, request)
}

func (geh *groupExpenseHandler) updateGroupExpenseDate(ctx context.Context, in UpdateGroupExpenseDateInput) error {
	return geh.groupExpenseService.UpdateExpenseDate(ctx, in.ProfileID, in.GroupExpenseID, in.Body.ExpenseDate)
}

func (geh *groupExpenseHandler) getGroupExpenses(ctx context.Context, in GetAllGroupExpensesInput) ([]dto.GroupExpenseResponse, error) {
	return geh.groupExpenseService.GetAll(ctx, in.ProfileID, in.Ownership, in.Status)
}

func (geh *groupExpenseHandler) getGroupExpenseDetails(ctx context.Context, in GetGroupExpenseDetailsInput) (dto.GroupExpenseResponse, error) {
	return geh.groupExpenseService.GetDetails(ctx, in.GroupExpenseID, in.ProfileID)
}

func (geh *groupExpenseHandler) confirmGroupExpenseDraft(ctx context.Context, in ConfirmGroupExpenseDraftInput) (dto.ExpenseConfirmationResponse, error) {
	return geh.groupExpenseService.ConfirmDraft(ctx, in.GroupExpenseID, in.ProfileID, in.DryRun)
}

func (geh *groupExpenseHandler) getRecentGroupExpenses(ctx context.Context, in GetRecentGroupExpensesInput) ([]dto.GroupExpenseResponse, error) {
	return geh.groupExpenseService.GetRecent(ctx, in.ProfileID)
}

func (geh *groupExpenseHandler) deleteGroupExpense(ctx context.Context, in DeleteGroupExpenseInput) error {
	return geh.groupExpenseService.Delete(ctx, in.ProfileID, in.GroupExpenseID)
}

func (geh *groupExpenseHandler) syncGroupExpenseParticipants(ctx context.Context, in SyncGroupExpenseParticipantsInput) error {
	request := dto.ExpenseParticipantsRequest{
		ParticipantProfileIDs: in.Body.ParticipantProfileIDs,
		ProxyByProfileIDs:     in.Body.ProxyByProfileIDs,
		PayerProfileID:        in.Body.PayerProfileID,
		UserProfileID:         in.ProfileID,
		GroupExpenseID:        in.GroupExpenseID,
	}

	return geh.groupExpenseService.SyncParticipants(ctx, request)
}

func (geh *groupExpenseHandler) Routes() []endpoint.Registrable {
	return []endpoint.Registrable{
		endpoint.New(endpoint.Endpoint[CreateGroupExpenseDraftInput, dto.GroupExpenseResponse]{
			OperationID: "create-group-expense-draft",
			Method:      http.MethodPost,
			Path:        "/api/v1/group-expenses",
			Summary:     "Create a draft group expense",
			Tags:        []string{"group-expenses"},
			SuccessCode: http.StatusCreated,
			Secured:     true,
			HandlerFunc: geh.createGroupExpenseDraft,
		}),
		endpoint.NewNoBody(endpoint.NoBodyEndpoint[UpdateGroupExpenseDateInput]{
			OperationID: "update-group-expense-date",
			Method:      http.MethodPut,
			Path:        "/api/v1/group-expenses/{groupExpenseID}/expense-date",
			Summary:     "Update the date of an unconfirmed group expense",
			Tags:        []string{"group-expenses"},
			Secured:     true,
			HandlerFunc: geh.updateGroupExpenseDate,
		}),
		endpoint.New(endpoint.Endpoint[GetAllGroupExpensesInput, []dto.GroupExpenseResponse]{
			OperationID: "get-group-expenses",
			Method:      http.MethodGet,
			Path:        "/api/v1/group-expenses",
			Summary:     "Get all group expenses",
			Tags:        []string{"group-expenses"},
			SuccessCode: http.StatusOK,
			Secured:     true,
			HandlerFunc: geh.getGroupExpenses,
		}),
		endpoint.New(endpoint.Endpoint[GetGroupExpenseDetailsInput, dto.GroupExpenseResponse]{
			OperationID: "get-group-expense-details",
			Method:      http.MethodGet,
			Path:        "/api/v1/group-expenses/{groupExpenseID}",
			Summary:     "Get group expense details",
			Tags:        []string{"group-expenses"},
			SuccessCode: http.StatusOK,
			Secured:     true,
			HandlerFunc: geh.getGroupExpenseDetails,
		}),
		endpoint.New(endpoint.Endpoint[ConfirmGroupExpenseDraftInput, dto.ExpenseConfirmationResponse]{
			OperationID: "confirm-group-expense-draft",
			Method:      http.MethodPatch,
			Path:        "/api/v1/group-expenses/{groupExpenseID}/confirmed",
			Summary:     "Confirm a draft group expense",
			Tags:        []string{"group-expenses"},
			SuccessCode: http.StatusOK,
			Secured:     true,
			HandlerFunc: geh.confirmGroupExpenseDraft,
		}),
		endpoint.New(endpoint.Endpoint[GetRecentGroupExpensesInput, []dto.GroupExpenseResponse]{
			OperationID: "get-recent-group-expenses",
			Method:      http.MethodGet,
			Path:        "/api/v1/group-expenses/recent",
			Summary:     "Get recent group expenses",
			Tags:        []string{"group-expenses"},
			SuccessCode: http.StatusOK,
			Secured:     true,
			HandlerFunc: geh.getRecentGroupExpenses,
		}),
		endpoint.NewNoBody(endpoint.NoBodyEndpoint[DeleteGroupExpenseInput]{
			OperationID: "delete-group-expense",
			Method:      http.MethodDelete,
			Path:        "/api/v1/group-expenses/{groupExpenseID}",
			Summary:     "Delete a group expense",
			Tags:        []string{"group-expenses"},
			Secured:     true,
			HandlerFunc: geh.deleteGroupExpense,
		}),
		endpoint.NewNoBody(endpoint.NoBodyEndpoint[SyncGroupExpenseParticipantsInput]{
			OperationID: "sync-group-expense-participants",
			Method:      http.MethodPut,
			Path:        "/api/v1/group-expenses/{groupExpenseID}/participants",
			Summary:     "Sync participants of a group expense",
			Tags:        []string{"group-expenses"},
			Secured:     true,
			HandlerFunc: geh.syncGroupExpenseParticipants,
		}),
	}
}
