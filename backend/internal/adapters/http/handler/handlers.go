package handler

import (
	"time"

	"github.com/itsLeonB/cashback/internal/adapters/http/middlewares"
	"github.com/itsLeonB/cashback/internal/provider"
	"github.com/itsLeonB/go-authkit/authgin"
)

type Handlers struct {
	SplitReminder         *SplitReminderHandler
	Auth                  *AuthHandler
	Friendship            *FriendshipHandler
	FriendshipRequest     *FriendshipRequestHandler
	Profile               *ProfileHandler
	TransferMethod        *TransferMethodHandler
	Debt                  *DebtHandler
	GroupExpense          *groupExpenseHandler
	ExpenseItem           *ExpenseItemHandler
	OtherFee              *OtherFeeHandler
	ExpenseBill           *ExpenseBillHandler
	ProfileTransferMethod *ProfileTransferMethodHandler
	Notification          *NotificationHandler
	PushSubscription      *PushSubscriptionHandler
	Subscription          *SubscriptionHandler
	Payment               *PaymentHandler
	Plan                  *PlanHandler
	Public                *PublicHandler

	emailLimiter *middlewares.ValueLimiter
}

func (h *Handlers) Shutdown() {
	h.emailLimiter.Stop()
}

func ProvideHandlers(services *provider.Services, transport *authgin.CookieTransport, previousTransports []*authgin.CookieTransport) *Handlers {
	emailLimiter := middlewares.NewValueLimiter(3.0/3600, 3, time.Hour)

	authHandler := NewAuthHandler(services.AuthKit, transport, services.Captcha, emailLimiter, previousTransports)

	return &Handlers{
		SplitReminder:         &SplitReminderHandler{Repository: services.SplitReminder},
		Auth:                  authHandler,
		Friendship:            NewFriendshipHandler(services.Friendship, services.FriendDetails, services.FriendshipBalance),
		FriendshipRequest:     NewFriendshipRequestHandler(services.FriendshipRequest),
		Profile:               NewProfileHandler(services.Profile),
		TransferMethod:        NewTransferMethodHandler(services.TransferMethod),
		Debt:                  NewDebtHandler(services.Debt),
		GroupExpense:          newGroupExpenseHandler(services.GroupExpense),
		ExpenseItem:           NewExpenseItemHandler(services.ExpenseItem),
		OtherFee:              NewOtherFeeHandler(services.OtherFee),
		ExpenseBill:           NewExpenseBillHandler(services.ExpenseBill),
		ProfileTransferMethod: &ProfileTransferMethodHandler{services.ProfileTransferMethod},
		Notification:          NewNotificationHandler(services.Notification),
		PushSubscription:      NewPushSubscriptionHandler(services.PushNotification),
		Subscription:          &SubscriptionHandler{services.Subscription, services.Payment},
		Payment:               &PaymentHandler{services.Payment},
		Plan:                  &PlanHandler{services.PlanVersion},
		Public:                NewPublicHandler(services.FriendDetails),
		emailLimiter:          emailLimiter,
	}
}
