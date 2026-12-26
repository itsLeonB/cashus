package message

import "github.com/google/uuid"

type SplitReminderCreated struct {
	ID                 uuid.UUID `json:"id"`
	RecipientProfileID uuid.UUID `json:"recipientProfileId"`
}

func (SplitReminderCreated) Type() string {
	return "split-reminder-created"
}
