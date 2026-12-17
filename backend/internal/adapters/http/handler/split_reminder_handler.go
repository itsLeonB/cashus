package handler

import (
	"context"

	"github.com/danielgtaylor/huma/v2"
	"github.com/danielgtaylor/huma/v2/adapters/humagin"
	"github.com/google/uuid"
	httpapi "github.com/itsLeonB/cashback/internal/adapters/http/huma"
	"github.com/itsLeonB/cashback/internal/domain/dto"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/endpoint"
)

type SplitReminderHandler struct {
	Repository service.SplitReminderService
}
type SendSplitReminderInput struct {
	httpapi.AuthInput
	FriendshipID uuid.UUID `path:"friendshipID"`
	Body         dto.SendSplitReminderRequest
}
type ListSplitRemindersInput struct {
	httpapi.AuthInput
	FriendshipID uuid.UUID `path:"friendshipID"`
}
type GetSplitReminderInput struct {
	httpapi.AuthInput
	ReminderID uuid.UUID `path:"reminderID"`
}

func (h *SplitReminderHandler) sendSplitReminder(ctx context.Context, in SendSplitReminderInput) (dto.SplitReminderResponse, error) {
	return h.Repository.Send(ctx, in.ProfileID, in.FriendshipID, in.Body)
}
func (h *SplitReminderHandler) listSplitReminders(ctx context.Context, in ListSplitRemindersInput) ([]dto.SplitReminderResponse, error) {
	return h.Repository.List(ctx, in.ProfileID, in.FriendshipID)
}
func (h *SplitReminderHandler) getSplitReminder(ctx context.Context, in GetSplitReminderInput) (dto.SplitReminderResponse, error) {
	return h.Repository.Get(ctx, in.ProfileID, in.ReminderID)
}

type DeleteSplitReminderInput struct {
	httpapi.AuthInput
	ReminderID           uuid.UUID  `path:"reminderID"`
	FriendshipID         uuid.UUID  `query:"friendshipId"`
	ExpectedFriendshipID *uuid.UUID `json:"-"`
}

func (in *DeleteSplitReminderInput) Resolve(ctx huma.Context) []error {
	if errs := in.AuthInput.Resolve(ctx); len(errs) > 0 {
		return errs
	}
	if humagin.Unwrap(ctx).Request.URL.Query().Has("friendshipId") {
		if ctx.Query("friendshipId") == "" {
			return []error{huma.Error422UnprocessableEntity("friendshipId must be a UUID")}
		}
		in.ExpectedFriendshipID = &in.FriendshipID
	}
	return nil
}

func (h *SplitReminderHandler) deleteSplitReminder(ctx context.Context, in DeleteSplitReminderInput) error {
	return h.Repository.Delete(ctx, in.ProfileID, in.ReminderID, in.ExpectedFriendshipID)
}
func (h *SplitReminderHandler) Routes() []endpoint.Registrable {
	return []endpoint.Registrable{
		endpoint.New(endpoint.Endpoint[SendSplitReminderInput, dto.SplitReminderResponse]{OperationID: "send-split-reminder", Method: "POST", Path: "/api/v1/friendships/{friendshipID}/split-reminders", Summary: "Save a split reminder", Tags: []string{"split-reminders"}, SuccessCode: 201, Secured: true, HandlerFunc: h.sendSplitReminder}),
		endpoint.New(endpoint.Endpoint[ListSplitRemindersInput, []dto.SplitReminderResponse]{OperationID: "list-split-reminders", Method: "GET", Path: "/api/v1/friendships/{friendshipID}/split-reminders", Summary: "List open split reminders", Tags: []string{"split-reminders"}, SuccessCode: 200, Secured: true, HandlerFunc: h.listSplitReminders}),
		endpoint.New(endpoint.Endpoint[GetSplitReminderInput, dto.SplitReminderResponse]{OperationID: "get-split-reminder", Method: "GET", Path: "/api/v1/split-reminders/{reminderID}", Summary: "Get a split reminder", Tags: []string{"split-reminders"}, SuccessCode: 200, Secured: true, HandlerFunc: h.getSplitReminder}),
		endpoint.NewNoBody(endpoint.NoBodyEndpoint[DeleteSplitReminderInput]{
			OperationID: "delete-split-reminder",
			Method:      "DELETE",
			Path:        "/api/v1/split-reminders/{reminderID}",
			Summary:     "Permanently delete a split reminder",
			Tags:        []string{"split-reminders"},
			Secured:     true,
			HandlerFunc: h.deleteSplitReminder,
		}),
	}
}
