package repository

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/dto"
	"github.com/itsLeonB/cashback/internal/domain/entity/users"
	"github.com/itsLeonB/cashback/internal/domain/message"
	"github.com/itsLeonB/ungerr"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type splitReminderRepository struct{ db *gorm.DB }

func NewSplitReminderRepository(db *gorm.DB) *splitReminderRepository {
	return &splitReminderRepository{db}
}

type reminderRow struct {
	dto.SplitReminderResponse `gorm:"embedded"`
	Status                    string
}

func (reminderRow) TableName() string { return "split_reminders" }

func accessibleFriendship(db *gorm.DB, actor, id uuid.UUID) (users.Friendship, error) {
	var f users.Friendship
	err := db.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ? AND (profile_id1 = ? OR profile_id2 = ?)", id, actor, actor).First(&f).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return f, ungerr.NotFoundError("friendship not found")
	}
	if err != nil {
		return f, ungerr.Wrap(err, "read friendship")
	}
	if f.Type == users.Anonymous {
		var profiles int64
		err := db.Model(&users.UserProfile{}).
			Where("id = ? AND user_id IS NOT NULL", actor).
			Where("EXISTS (SELECT 1 FROM user_profiles WHERE id IN (?, ?) AND id <> ? AND user_id IS NULL)", f.ProfileID1, f.ProfileID2, actor).
			Count(&profiles).Error
		if err != nil {
			return f, ungerr.Wrap(err, "check private friendship owner")
		}
		if profiles != 1 {
			return f, ungerr.NotFoundError("friendship not found")
		}
	} else if f.Type != users.Real {
		return f, ungerr.NotFoundError("friendship not found")
	}
	return f, nil
}

func (r *splitReminderRepository) Send(ctx context.Context, actor, friendship uuid.UUID, description string, mealDate time.Time) (dto.SplitReminderResponse, bool, error) {
	var direct bool
	var row reminderRow
	err := r.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		f, err := accessibleFriendship(tx, actor, friendship)
		if err != nil {
			return err
		}
		direct = f.Type == users.Real
		recipient := f.ProfileID1
		if recipient == actor {
			recipient = f.ProfileID2
		}
		query := tx.Where("sender_profile_id = ? AND recipient_profile_id = ? AND status = 'OPEN' AND meal_date = ?", actor, recipient, mealDate)
		var candidates []reminderRow
		if err := query.Find(&candidates).Error; err != nil {
			return ungerr.Wrap(err, "check duplicate reminder")
		}
		normalized := strings.ToLower(description)
		for _, candidate := range candidates {
			if strings.ToLower(candidate.Description) == normalized {
				return ungerr.ConflictError("an open reminder already exists for this meal")
			}
		}
		row = reminderRow{SplitReminderResponse: dto.SplitReminderResponse{FriendshipID: friendship, SenderProfileID: actor, RecipientProfileID: recipient, Description: description, MealDate: &mealDate}, Status: "OPEN"}
		row.CreatedAt = time.Now().UTC().Truncate(time.Microsecond)
		row.UpdatedAt = row.CreatedAt
		if err := tx.Create(&row).Error; err != nil {
			return ungerr.Wrap(err, "create reminder")
		}
		if direct {
			alert := message.SplitReminderCreated{ID: row.ID, RecipientProfileID: recipient}.Notification()
			if err := tx.Create(&alert).Error; err != nil {
				return ungerr.Wrap(err, "create split reminder notification")
			}
		}
		return nil
	})
	if row.MealDate != nil {
		utc := row.MealDate.UTC()
		row.MealDate = &utc
	}
	row.CreatedAt = row.CreatedAt.UTC()
	row.UpdatedAt = row.UpdatedAt.UTC()
	return row.SplitReminderResponse, direct && err == nil, err
}

func (r *splitReminderRepository) List(ctx context.Context, actor, friendship uuid.UUID) ([]dto.SplitReminderResponse, error) {
	result := []dto.SplitReminderResponse{}
	err := r.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if _, err := accessibleFriendship(tx, actor, friendship); err != nil {
			return err
		}
		var rows []reminderRow
		if err := outstanding(tx, actor).Where("friendship_id = ?", friendship).Order("created_at DESC, id DESC").Find(&rows).Error; err != nil {
			return ungerr.Wrap(err, "list reminders")
		}
		for _, row := range rows {
			if row.MealDate != nil {
				utc := row.MealDate.UTC()
				row.MealDate = &utc
			}
			row.CreatedAt = row.CreatedAt.UTC()
			row.UpdatedAt = row.UpdatedAt.UTC()
			result = append(result, row.SplitReminderResponse)
		}
		return nil
	})
	return result, err
}
func outstanding(db *gorm.DB, actor uuid.UUID) *gorm.DB {
	friendship := db.Table("friendships").Select("1").
		Where("id = split_reminders.friendship_id").
		Where(`type = ? OR (type = ? AND sender_profile_id = ?
			AND EXISTS (SELECT 1 FROM user_profiles WHERE id = sender_profile_id AND user_id IS NOT NULL)
			AND EXISTS (SELECT 1 FROM user_profiles WHERE id = recipient_profile_id AND user_id IS NULL))`, users.Real, users.Anonymous, actor).
		Where(`(profile_id1 = sender_profile_id AND profile_id2 = recipient_profile_id)
			OR (profile_id1 = recipient_profile_id AND profile_id2 = sender_profile_id)`)
	return db.Where("status = 'OPEN' AND (sender_profile_id = ? OR recipient_profile_id = ?)", actor, actor).
		Where("EXISTS (?)", friendship)
}

func (r *splitReminderRepository) Get(ctx context.Context, actor, id uuid.UUID) (dto.SplitReminderResponse, error) {
	var row reminderRow
	err := outstanding(r.db.WithContext(ctx), actor).Where("id = ?", id).Take(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return dto.SplitReminderResponse{}, ungerr.NotFoundError("reminder not found")
	}
	if err != nil {
		return dto.SplitReminderResponse{}, ungerr.Wrap(err, "read reminder")
	}
	if row.MealDate != nil {
		utc := row.MealDate.UTC()
		row.MealDate = &utc
	}
	row.CreatedAt = row.CreatedAt.UTC()
	row.UpdatedAt = row.UpdatedAt.UTC()
	return row.SplitReminderResponse, nil
}

func (r *splitReminderRepository) Delete(ctx context.Context, actor, id uuid.UUID, expectedFriendship *uuid.UUID) error {
	query := outstanding(r.db.WithContext(ctx), actor).Where("id = ?", id)
	if expectedFriendship != nil {
		query = query.Where("friendship_id = ?", *expectedFriendship)
	}
	result := query.Delete(&reminderRow{})
	if result.Error != nil {
		return ungerr.Wrap(result.Error, "delete reminder")
	}
	if result.RowsAffected == 0 {
		return ungerr.NotFoundError("reminder not found")
	}
	return nil
}
