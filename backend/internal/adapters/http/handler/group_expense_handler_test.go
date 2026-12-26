package handler

import (
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/endpoint"

	"github.com/danielgtaylor/huma/v2"
	"github.com/stretchr/testify/assert"
)

func TestGroupExpenseDateValidation(t *testing.T) {
	router, api := newAuthedDebtRouter(t)
	svc := service.NewGroupExpenseService(nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil)
	endpoint.RegisterAll(api, newGroupExpenseHandler(svc).Routes())
	const base = "/api/v1/group-expenses"
	for _, tc := range []struct {
		name, method, body string
		status             int
	}{
		{"post invalid", "POST", `{"currency":"USD","expenseDate":"2023-02-29"}`, 422},
		{"post future", "POST", `{"currency":"USD","expenseDate":"9999-12-31"}`, 422},
		{"post null", "POST", `{"currency":"USD","expenseDate":null}`, 422},
		{"post empty", "POST", `{"currency":"USD","expenseDate":""}`, 422},
		{"post malformed", "POST", "{", 400},
		{"put missing", "PUT", "{}", 422},
		{"put invalid", "PUT", `{"expenseDate":"2023-02-29"}`, 422},
		{"put future", "PUT", `{"expenseDate":"9999-12-31"}`, 422},
		{"put malformed", "PUT", "{", 400},
	} {
		t.Run(tc.name, func(t *testing.T) {
			path := base
			if tc.method == "PUT" {
				path += "/" + uuid.NewString() + "/expense-date"
			}
			req := httptest.NewRequest(tc.method, path, strings.NewReader(tc.body))
			req.Header.Set("Content-Type", "application/json")
			rec := httptest.NewRecorder()
			router.ServeHTTP(rec, req)
			assert.Equal(t, tc.status, rec.Code, rec.Body.String())
		})
	}
}

// TestSyncGroupExpenseParticipantsInput_DuplicateProfileIDs_RejectedBySchema
// proves ParticipantProfileIDs' `uniqueItems:"true"` tag (CASH-16) - which
// replaced GroupExpenseService.validateAndGetParticipants's imperative
// "duplicate participant profile IDs given" check - is actually enforced by
// huma's schema validation, not just documented in /openapi.json.
func TestSyncGroupExpenseParticipantsInput_DuplicateProfileIDs_RejectedBySchema(t *testing.T) {
	registry := huma.NewMapRegistry("#/prefix", huma.DefaultSchemaNamer)
	bodyType := reflect.TypeOf(SyncGroupExpenseParticipantsInput{}.Body)
	schema := huma.SchemaFromType(registry, bodyType)

	dup := "11111111-1111-1111-1111-111111111111"
	payload := map[string]any{
		"participantProfileIds": []any{dup, dup},
		"payerProfileId":        dup,
	}

	res := &huma.ValidateResult{}
	huma.Validate(registry, schema, huma.NewPathBuffer([]byte(""), 0), huma.ModeWriteToServer, payload, res)
	assert.NotEmpty(t, res.Errors, "duplicate participant profile IDs should fail schema validation")
}

// TestSyncGroupExpenseParticipantsInput_UniqueProfileIDs_PassesSchema proves
// the uniqueItems tag doesn't also reject a valid, deduplicated list.
func TestSyncGroupExpenseParticipantsInput_UniqueProfileIDs_PassesSchema(t *testing.T) {
	registry := huma.NewMapRegistry("#/prefix", huma.DefaultSchemaNamer)
	bodyType := reflect.TypeOf(SyncGroupExpenseParticipantsInput{}.Body)
	schema := huma.SchemaFromType(registry, bodyType)

	a := "11111111-1111-1111-1111-111111111111"
	b := "22222222-2222-2222-2222-222222222222"
	payload := map[string]any{
		"participantProfileIds": []any{a, b},
		"payerProfileId":        a,
	}

	res := &huma.ValidateResult{}
	huma.Validate(registry, schema, huma.NewPathBuffer([]byte(""), 0), huma.ModeWriteToServer, payload, res)
	assert.Empty(t, res.Errors)
}
