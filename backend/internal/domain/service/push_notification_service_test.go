package service

import (
	"testing"

	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/message"
	"github.com/stretchr/testify/require"
)

func TestPushDeliverDisabled(t *testing.T) {
	t.Parallel()
	// Nil boundaries fail on any transaction, subscription read, notification update, or send.
	svc := NewPushNotificationService(nil, nil, nil, nil)
	require.NotPanics(t, func() {
		require.NoError(t, svc.Deliver(t.Context(), message.NotificationCreated{ID: uuid.New()}))
	})
}
