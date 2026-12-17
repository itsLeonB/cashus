package dto

import (
	"encoding/json"
	"reflect"
	"testing"

	"github.com/danielgtaylor/huma/v2"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestSplitReminderResponseSchema(t *testing.T) {
	registry := huma.NewMapRegistry("#/components/schemas/", huma.DefaultSchemaNamer)
	schema := registry.Schema(reflect.TypeOf(SplitReminderResponse{}), false, "")
	assert.True(t, schema.Properties["mealDate"].Nullable)
	encoded, err := json.Marshal(SplitReminderResponse{})
	require.NoError(t, err)
	var body map[string]any
	require.NoError(t, json.Unmarshal(encoded, &body))
	assert.Contains(t, body, "mealDate")
	assert.Nil(t, body["mealDate"])
	for _, field := range []string{"status", "closedAt", "expenseId", "draftExpenseId"} {
		assert.NotContains(t, schema.Properties, field)
		assert.NotContains(t, body, field)
	}
}
