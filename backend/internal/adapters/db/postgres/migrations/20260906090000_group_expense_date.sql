-- +goose Up
ALTER TABLE group_expenses ADD COLUMN expense_date date;

UPDATE group_expenses AS g
SET expense_date = CASE WHEN g.status = 'CONFIRMED' THEN
    COALESCE(
        -- Before CASH-8, generated debts could contain Go's zero date.
        (SELECT min(d.transaction_date) FROM debt_transactions AS d
         WHERE d.group_expense_id = g.id AND d.transaction_date <> DATE '0001-01-01'),
        (g.updated_at AT TIME ZONE 'UTC')::date
    )
    ELSE (g.created_at AT TIME ZONE 'UTC')::date
END;

ALTER TABLE group_expenses
    ALTER COLUMN expense_date SET NOT NULL,
    ALTER COLUMN expense_date SET DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date;

-- +goose Down
ALTER TABLE group_expenses DROP COLUMN expense_date;
