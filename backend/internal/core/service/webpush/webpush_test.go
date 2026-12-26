package webpush

import (
	"testing"

	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/stretchr/testify/assert"
)

func TestSendReturnsErrorWithoutHTTPResponse(t *testing.T) {
	client := NewWebPush(config.Push{})
	assert.Error(t, client.Send(Subscription{Keys: Keys{Auth: "!"}}))
}
