package notification

import (
	"github.com/itsLeonB/cashback/internal/domain/entity"
	"github.com/itsLeonB/cashback/internal/domain/message"
)

type splitReminderCreatedResolver struct{}

func (splitReminderCreatedResolver) Type() string {
	return message.SplitReminderCreated{}.Type()
}

func (splitReminderCreatedResolver) ResolveTitle(entity.Notification) (string, error) {
	return "New split reminder", nil
}
