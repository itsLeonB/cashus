package webpush

import (
	"net/http"
	"testing"

	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/stretchr/testify/assert"
)

func TestPushRequestHasTimeout(t *testing.T) {
	client, ok := NewWebPush(config.Push{}).opts.HTTPClient.(*http.Client)
	if assert.True(t, ok) {
		assert.Positive(t, client.Timeout)
	}
}

func TestSendReturnsErrorWithoutHTTPResponse(t *testing.T) {
	client := NewWebPush(config.Push{})
	assert.Error(t, client.Send(Subscription{Keys: Keys{Auth: "!"}}))
}
