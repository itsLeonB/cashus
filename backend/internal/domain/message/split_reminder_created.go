package message

import (
	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/entity"
)

type SplitReminderCreated struct {
	ID                 uuid.UUID `json:"id"`
	RecipientProfileID uuid.UUID `json:"recipientProfileId"`
}

func (msg SplitReminderCreated) Notification() entity.Notification {
	return entity.Notification{
		ProfileID:  msg.RecipientProfileID,
		Type:       msg.Type(),
		EntityType: "split-reminder",
		EntityID:   msg.ID,
		Metadata:   []byte("{}"),
	}
}

func (SplitReminderCreated) Type() string {
	return "split-reminder-created"
}
