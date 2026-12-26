package provider

import (
	"errors"

	"github.com/google/uuid"
	"github.com/google/wire"
	appembed "github.com/itsLeonB/cashback"
	authadapter "github.com/itsLeonB/cashback/internal/adapters/auth"
	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/cashback/internal/core/logger"
	"github.com/itsLeonB/cashback/internal/core/otel"
	"github.com/itsLeonB/cashback/internal/core/service/cache"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/domain/service/fee"
	"github.com/itsLeonB/cashback/internal/domain/service/monetization"
	"github.com/itsLeonB/cashback/internal/domain/service/monetization/payment"
	"github.com/itsLeonB/go-authkit"
	"github.com/itsLeonB/ungerr"
	"github.com/markbates/goth/providers/google"
)

// ServiceSet is the wire provider set for the top-level Services.
var ServiceSet = wire.NewSet(ProvideServices)

type Services struct {
	SplitReminder service.SplitReminderService
	// Auth
	AuthKit *authkit.AuthKit
	Captcha service.CaptchaService

	// Users
	User              service.UserService
	Profile           service.ProfileService
	Friendship        service.FriendshipService
	FriendshipRequest service.FriendshipRequestService
	FriendDetails     service.FriendDetailsService

	// Debts
	Debt                  service.DebtService
	FriendshipBalance     service.FriendshipBalanceService
	TransferMethod        service.TransferMethodService
	ProfileTransferMethod service.ProfileTransferMethodService

	// Expenses
	GroupExpense service.GroupExpenseService
	ExpenseBill  service.ExpenseBillService
	ExpenseItem  service.ExpenseItemService
	OtherFee     service.OtherFeeService

	// Monetization
	Plan         monetization.PlanService
	PlanVersion  monetization.PlanVersionService
	Subscription monetization.SubscriptionService
	Payment      monetization.PaymentService

	// Infra
	Notification     service.NotificationService
	PushNotification service.PushNotificationService
}

func ProvideServices(
	repos *Repositories,
	coreSvc *CoreServices,
) (*Services, func(), error) {
	authConfig := config.Global.Auth
	appConfig := config.Global.App
	oauthConfig := config.Global.OAuthProviders
	paymentConfig := config.Global.Payment

	paymentGateway, err := payment.NewGateway(paymentConfig)
	if err != nil {
		return nil, nil, ungerr.Wrap(err, "error creating payment gateway")
	}

	subs := monetization.NewSubscriptionService(repos.Transactor, repos.Subscription, repos.PlanVersion, coreSvc.Queue)
	payment := monetization.NewPaymentService(paymentGateway, repos.Transactor, repos.Payment, coreSvc.Queue, subs)
	subsLimit := service.NewSubscriptionLimitService(subs, repos.ExpenseBill)

	friendshipBalance := service.NewFriendshipBalanceService(repos.DebtTransaction, repos.Friendship, repos.FriendshipBalance)

	profile := service.NewProfileService(
		repos.Transactor,
		repos.Profile,
		repos.User,
		repos.Friendship,
		repos.FriendshipRequest,
		repos.DebtTransaction,
		repos.ProfileTransferMethod,
		repos.GroupExpense,
		repos.ExpenseItem,
		repos.OtherFee,
		repos.Notification,
		repos.PushSubscription,
		subs,
		subsLimit,
		friendshipBalance,
	)
	user := service.NewUserService(repos.Transactor, repos.User, profile, repos.PasswordResetToken, coreSvc.Mail)
	friendship := service.NewFriendshipService(repos.Transactor, repos.Friendship, profile)
	pushNotification := service.NewPushNotificationService(repos.PushSubscription, repos.Notification, repos.Transactor, coreSvc.WebPush)

	// Auth adapters bridge authkit store interfaces to existing repos/infra.
	userStore := authadapter.NewUserStore(repos.User, profile)
	sessionStore := authadapter.NewSessionStore(repos.Session)
	refreshTokenStore := authadapter.NewRefreshTokenStore(repos.RefreshToken)
	resetTokenStore := authadapter.NewResetTokenStore(repos.PasswordResetToken)
	oauthAccountStore := authadapter.NewOAuthAccountStore(repos.OAuthAccount)
	mailAdapter := authadapter.NewMailAdapter(coreSvc.Mail)
	sessionCache := cache.NewInMemoryCache[uuid.UUID](authConfig.TokenDuration)
	cacheAdapter := authadapter.NewSessionCacheAdapter(sessionCache)

	hooks := newAuthKitHooks(repos.Transactor, pushNotification, profile, friendship)

	authKitCfg := authkit.Config{
		VerificationURL:  appConfig.RegisterVerificationUrl,
		ResetPasswordURL: appConfig.ResetPasswordUrl,
		RefreshTokenTTL:  authConfig.RefreshTokenDuration,
		JWTIssuer:        authConfig.Issuer,
		JWTSecret:        authConfig.SecretKey,
		JWTDuration:      authConfig.TokenDuration,
		Tracer:           otel.Tracer,
	}

	authKitDeps := authkit.Deps{
		Tx:       repos.Transactor,
		Users:    userStore,
		Sessions: sessionStore,
		Refresh:  refreshTokenStore,
		Resets:   resetTokenStore,
		OAuth:    oauthAccountStore,
		Mail:     mailAdapter,
		Cache:    cacheAdapter,
		State:    coreSvc.State,
		Providers: []authkit.ProviderConfig{
			{Provider: google.New(oauthConfig.Google.ClientID, oauthConfig.Google.ClientSecret, oauthConfig.Google.RedirectUrl, "email", "profile"), Trusted: true},
		},
	}

	friendReq := service.NewFriendshipRequestService(repos.Transactor, friendship, profile, repos.FriendshipRequest, coreSvc.Queue)

	groupExpense := service.NewGroupExpenseService(friendship, repos.GroupExpense, repos.Transactor, fee.NewFeeCalculatorRegistry(), repos.OtherFee, repos.ExpenseBill, coreSvc.LLM, coreSvc.Image, coreSvc.Queue, coreSvc.Langfuse, profile)

	// authKit is constructed here, before transferMethod, specifically so
	// that on failure the only background resource requiring rollback is
	// sessionCache (an authKit dependency, so it necessarily exists by this
	// point already). transferMethod's own cache is built after this check
	// succeeds, so it's simply never started on this failure path instead of
	// needing its own rollback.
	authKit, err := newAuthKit(authKitCfg, authKitDeps, hooks)
	if err != nil {
		if e := sessionCache.Shutdown(); e != nil {
			logger.Error(ungerr.Wrap(e, "error shutting down session cache after authkit construction failure"))
		}
		return nil, nil, err
	}

	transferMethod := service.NewTransferMethodService(repos.TransferMethod, coreSvc.Storage, appConfig.BucketNameTransferMethods, appembed.TransferMethodAssets)
	debt := service.NewDebtService(repos.DebtTransaction, transferMethod, friendship, profile, groupExpense, coreSvc.Queue, repos.Transactor, friendshipBalance)

	services := &Services{
		SplitReminder: service.NewSplitReminderService(repos.SplitReminder, coreSvc.Queue),
		AuthKit:       authKit,
		Captcha:       service.NewTurnstileService(authConfig.TurnstileSecretKey),

		User:              user,
		Profile:           profile,
		Friendship:        friendship,
		FriendshipRequest: friendReq,
		FriendDetails:     service.NewFriendDetailsService(debt, profile, friendship),

		Debt:                  debt,
		FriendshipBalance:     friendshipBalance,
		TransferMethod:        transferMethod,
		ProfileTransferMethod: service.NewProfileTransferMethodService(profile, repos.ProfileTransferMethod, transferMethod, friendship),

		GroupExpense: groupExpense,
		ExpenseBill:  service.NewExpenseBillService(coreSvc.Queue, repos.ExpenseBill, repos.Transactor, coreSvc.Image, coreSvc.OCR, groupExpense, subsLimit),
		ExpenseItem:  service.NewExpenseItemService(repos.Transactor, repos.ExpenseItem, groupExpense),
		OtherFee:     service.NewOtherFeeService(repos.Transactor, repos.GroupExpense, repos.OtherFee, groupExpense),

		Plan:         monetization.NewPlanService(repos.Transactor, repos.Plan, repos.PlanVersion),
		PlanVersion:  monetization.NewPlanVersionService(repos.Transactor, repos.PlanVersion),
		Subscription: subs,
		Payment:      payment,

		Notification:     service.NewNotificationService(repos.Notification, debt, friendReq, friendship, groupExpense, coreSvc.Queue),
		PushNotification: pushNotification,
	}

	cleanup := func() {
		if err := errors.Join(services.AuthKit.Shutdown(), services.TransferMethod.Shutdown()); err != nil {
			logger.Error(err)
		}
	}

	return services, cleanup, nil
}

func newAuthKit(cfg authkit.Config, deps authkit.Deps, hooks authkit.Hooks) (*authkit.AuthKit, error) {
	kit, err := authkit.New(cfg, deps, hooks)
	if err != nil {
		return nil, ungerr.Wrap(err, "error creating authkit instance")
	}
	return kit, nil
}
