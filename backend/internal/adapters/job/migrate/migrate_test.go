package migrate

import (
	"database/sql"
	"testing"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestSetupLockTimeout(t *testing.T) {
	db, err := sql.Open("pgx", "")
	require.NoError(t, err)
	t.Cleanup(func() { assert.NoError(t, db.Close()) })

	for _, tt := range []struct {
		name    string
		timeout time.Duration
		invalid bool
	}{
		{name: "negative", timeout: -time.Second, invalid: true},
		{name: "negative fraction", timeout: -time.Nanosecond, invalid: true},
		{name: "zero", invalid: true},
		{name: "below minimum", timeout: time.Second - time.Nanosecond, invalid: true},
		{name: "minimum", timeout: time.Second},
		{name: "fractional seconds", timeout: 1500 * time.Millisecond},
		{name: "configured default", timeout: time.Minute},
		{name: "maximum duration", timeout: time.Duration(1<<63 - 1)},
	} {
		t.Run(tt.name, func(t *testing.T) {
			runner, err := Setup(db, tt.timeout)
			if tt.invalid {
				assert.ErrorContains(t, err, "migration lock timeout must be at least 1s")
				assert.Nil(t, runner)
				return
			}
			assert.NoError(t, err)
			assert.NotNil(t, runner)
		})
	}
}
