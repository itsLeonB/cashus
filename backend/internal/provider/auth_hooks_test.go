package provider

import (
	"context"
	"testing"

	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/entity"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/mocks"
	"github.com/itsLeonB/go-crud"
	"github.com/stretchr/testify/mock"
	"github.com/stretchr/testify/require"
)

type logoutPushRepository struct {
	*mocks.MockRepository[entity.PushSubscription]
}

func (*logoutPushRepository) Upsert(context.Context, entity.PushSubscription) error {
	panic("unexpected subscription write during logout")
}

func (*logoutPushRepository) RepointProfile(context.Context, uuid.UUID, uuid.UUID) error {
	panic("unexpected profile change during logout")
}

func TestBeforeLogoutCleansPushSubscriptionsWhenDisabled(t *testing.T) {
	sessionID := uuid.New()
	sub := entity.PushSubscription{SessionID: uuid.NullUUID{UUID: sessionID, Valid: true}}
	db := mocks.NewMockRepository[entity.PushSubscription](t)
	db.On("FindAll", mock.Anything, mock.MatchedBy(func(spec crud.Specification[entity.PushSubscription]) bool {
		return spec.Model.SessionID.Valid && spec.Model.SessionID.UUID == sessionID
	})).Return([]entity.PushSubscription{sub}, nil).Once()
	db.On("DeleteMany", mock.Anything, []entity.PushSubscription{sub}).Return(nil).Once()
	repo := &logoutPushRepository{MockRepository: db}
	svc := service.NewPushNotificationService(repo, nil, nil, nil)
	hooks := newAuthKitHooks(nil, svc, nil, nil)
	require.NoError(t, hooks.BeforeLogout(t.Context(), sessionID.String()))
}
