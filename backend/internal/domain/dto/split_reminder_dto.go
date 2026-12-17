package dto

import (
	"time"

	"github.com/google/uuid"
)

type SendSplitReminderRequest struct {
	Description string `json:"description"`
	MealDate    string `json:"mealDate" format:"date-time"`
}

type SplitReminderResponse struct {
	ID                 uuid.UUID  `json:"id" gorm:"primaryKey;default:uuidv7()"`
	FriendshipID       uuid.UUID  `json:"friendshipId"`
	SenderProfileID    uuid.UUID  `json:"senderProfileId"`
	RecipientProfileID uuid.UUID  `json:"recipientProfileId"`
	Description        string     `json:"description"`
	MealDate           *time.Time `json:"mealDate" nullable:"true"`
	CreatedAt          time.Time  `json:"createdAt"`
	UpdatedAt          time.Time  `json:"updatedAt"`
}
