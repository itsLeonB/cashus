package repository

import (
	"context"
	"time"

	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/dto"
)

type SplitReminderRepository interface {
	Send(context.Context, uuid.UUID, uuid.UUID, string, time.Time) (reminder dto.SplitReminderResponse, direct bool, err error)
	List(context.Context, uuid.UUID, uuid.UUID) ([]dto.SplitReminderResponse, error)
	Get(context.Context, uuid.UUID, uuid.UUID) (dto.SplitReminderResponse, error)
	Delete(context.Context, uuid.UUID, uuid.UUID, *uuid.UUID) error
}
