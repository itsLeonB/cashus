//go:build integration

package handler

import (
	"encoding/json"
	"testing"

	"github.com/google/uuid"
	"github.com/stretchr/testify/require"
)

func TestGroupExpenseDateHTTPPostgres(t *testing.T) {
	db := newFinanceTestDB(t).WithContext(t.Context())
	router := reminderFinanceRouter(db, &reminderQueue{})
	creator, participant := uuid.NewString(), uuid.NewString()
	require.NoError(t, db.Exec(`INSERT INTO user_profiles(id,name) VALUES (?, 'Creator'), (?, 'Participant')`, creator, participant).Error)
	const base = "/api/v1/group-expenses"
	type expense struct {
		ID   string `json:"id"`
		Date string `json:"expenseDate"`
	}
	var detail struct {
		Data expense `json:"data"`
	}
	created := reminderRequest(router, "POST", base, `{"currency":"USD","expenseDate":"2024-01-01"}`, creator)
	require.Equal(t, 201, created.Code, created.Body.String())
	require.NoError(t, json.Unmarshal(created.Body.Bytes(), &detail))
	require.Equal(t, "2024-01-01", detail.Data.Date)
	id := detail.Data.ID
	path := base + "/" + id
	require.NoError(t, db.Exec("UPDATE group_expenses SET status='READY' WHERE id=?", id).Error)
	require.NoError(t, db.Exec("INSERT INTO group_expense_participants(group_expense_id,participant_profile_id,share_amount) VALUES (?,?,1)", id, participant).Error)
	item := uuid.NewString()
	require.NoError(t, db.Exec("INSERT INTO group_expense_items(id,group_expense_id,name,amount,quantity) VALUES (?,?,'Lunch',10,1)", item, id).Error)
	require.NoError(t, db.Exec("INSERT INTO group_expense_item_participants(expense_item_id,profile_id,allocated_amount) VALUES (?,?,10)", item, participant).Error)
	// Reject even no-op association upserts during a date-only edit.
	require.NoError(t, db.Exec(`CREATE FUNCTION reject_date_edit_item_write() RETURNS trigger LANGUAGE plpgsql AS $$
		BEGIN RAISE EXCEPTION 'date edit must not write items'; END $$`).Error)
	for _, table := range []string{"group_expense_items", "group_expense_item_participants"} {
		require.NoError(t, db.Exec("CREATE TRIGGER reject_date_edit_item_write BEFORE INSERT OR UPDATE OR DELETE ON "+table+
			" FOR EACH STATEMENT EXECUTE FUNCTION reject_date_edit_item_write()").Error)
	}
	const update = `{"expenseDate":"2024-02-29"}`
	require.Equal(t, 404, reminderRequest(router, "PUT", path+"/expense-date", update, participant).Code)
	require.Equal(t, 404, reminderRequest(router, "PUT", base+"/"+uuid.NewString()+"/expense-date", update, creator).Code)
	edited := reminderRequest(router, "PUT", path+"/expense-date", update, creator)
	require.Equal(t, 204, edited.Code, edited.Body.String())
	require.Empty(t, edited.Body.String())
	for _, actor := range []string{creator, participant} {
		resp := reminderRequest(router, "GET", path, "", actor)
		require.Equal(t, 200, resp.Code, resp.Body.String())
		require.Contains(t, resp.Body.String(), `"expenseDate":"2024-02-29"`)
	}
	require.NoError(t, db.Exec(`INSERT INTO group_expenses(creator_profile_id,total_amount,expense_date) SELECT ?,10,'2024-01-10'::date-n FROM generate_series(1,5) n`, creator).Error)
	for _, tc := range []struct {
		suffix, actor string
		count         int
	}{{"?status=UNCONFIRMED", creator, 6}, {"?ownership=PARTICIPATING", participant, 1}, {"/recent", creator, 5}, {"/recent", participant, 1}} {
		resp := reminderRequest(router, "GET", base+tc.suffix, "", tc.actor)
		require.Equal(t, 200, resp.Code, resp.Body.String())
		var list struct {
			Data []expense `json:"data"`
		}
		require.NoError(t, json.Unmarshal(resp.Body.Bytes(), &list))
		require.Len(t, list.Data, tc.count)
		require.Equal(t, expense{id, "2024-02-29"}, list.Data[0])
	}
	require.NoError(t, db.Exec("UPDATE group_expenses SET status='CONFIRMED' WHERE id=?", id).Error)
	require.Equal(t, 422, reminderRequest(router, "PUT", path+"/expense-date", update, creator).Code)
}
