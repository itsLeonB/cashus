package config

import (
	"os"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestLoadPush(t *testing.T) {
	keys := []string{"PUSH_VAPID_PUBLIC_KEY", "PUSH_VAPID_PRIVATE_KEY", "PUSH_VAPID_SUBJECT"}
	for _, tc := range []struct {
		name      string
		values    [3]string
		absent    bool
		wantError bool
		enabled   bool
	}{
		{name: "absent", absent: true},
		{name: "empty"},
		{name: "public only", values: [3]string{"test-public", "", ""}, wantError: true},
		{name: "private only", values: [3]string{"", "test-private", ""}, wantError: true},
		{name: "subject only", values: [3]string{"", "", "test-subject"}, wantError: true},
		{name: "missing subject", values: [3]string{"test-public", "test-private", ""}, wantError: true},
		{name: "missing private", values: [3]string{"test-public", "", "test-subject"}, wantError: true},
		{name: "missing public", values: [3]string{"", "test-private", "test-subject"}, wantError: true},
		{name: "complete", values: [3]string{"test-public", "test-private", "test-subject"}, enabled: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			for i, key := range keys {
				t.Setenv(key, tc.values[i])
				if tc.absent {
					require.NoError(t, os.Unsetenv(key))
				}
			}
			cfg, err := LoadPush()
			if tc.wantError {
				require.Error(t, err)
				assert.Contains(t, err.Error(), "PUSH_VAPID_PUBLIC_KEY, PUSH_VAPID_PRIVATE_KEY, and PUSH_VAPID_SUBJECT must all be set or all be empty")
				assert.NotContains(t, err.Error(), "test-")
				return
			}
			require.NoError(t, err)
			assert.Equal(t, tc.enabled, cfg.Enabled())
			assert.Equal(t, tc.values, [3]string{cfg.VapidPublicKey, cfg.VapidPrivateKey, cfg.VapidSubject})
		})
	}
}
