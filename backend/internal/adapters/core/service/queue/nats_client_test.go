package queue

import (
	"context"
	"errors"
	"os"
	"testing"
	"testing/synctest"
	"time"

	"github.com/itsLeonB/cashback/internal/adapters/core/service/natsconn/natsconntest"
	"github.com/itsLeonB/cashback/internal/core/logger"
	"github.com/nats-io/nats.go/jetstream"
	"github.com/stretchr/testify/assert"
	"go.opentelemetry.io/otel/trace"
)

func TestMain(m *testing.M) {
	logger.Init("test")
	os.Exit(m.Run())
}

type fakeMsg struct{ Name string }

func (fakeMsg) Type() string { return "fake.type" }

type fakeJS struct {
	jetstream.JetStream
	publishErr error
	published  []string
	onPublish  func(context.Context) error
}

func (f *fakeJS) Publish(ctx context.Context, subject string, _ []byte, _ ...jetstream.PublishOpt) (*jetstream.PubAck, error) {
	if f.onPublish != nil {
		if err := f.onPublish(ctx); err != nil {
			return nil, err
		}
	}
	if f.publishErr != nil {
		return nil, f.publishErr
	}
	f.published = append(f.published, subject)
	return &jetstream.PubAck{Stream: "TASKS", Sequence: 1}, nil
}

func TestPerCallNATSTaskQueue_Enqueue_ClosesOnSuccess(t *testing.T) {
	js := &fakeJS{}
	fc := &natsconntest.Fake{JS: js}
	q := NewPerCallNATSTaskQueue(fc.Connect)

	assert.NoError(t, q.Enqueue(context.Background(), fakeMsg{Name: "a"}))

	assert.Equal(t, []string{"fake.type"}, js.published)
	assert.Equal(t, 1, fc.Connects)
	assert.Equal(t, 1, fc.Closes)
}

func TestPerCallNATSTaskQueue_Enqueue_ClosesOnPublishError(t *testing.T) {
	fc := &natsconntest.Fake{JS: &fakeJS{publishErr: errors.New("boom")}}
	q := NewPerCallNATSTaskQueue(fc.Connect)

	assert.Error(t, q.Enqueue(context.Background(), fakeMsg{}))

	assert.Equal(t, 1, fc.Connects)
	assert.Equal(t, 1, fc.Closes)
}

func TestPerCallNATSTaskQueue_Enqueue_ConnectErrorSurfaces(t *testing.T) {
	fc := &natsconntest.Fake{Err: errors.New("down")}
	q := NewPerCallNATSTaskQueue(fc.Connect)

	assert.Error(t, q.Enqueue(context.Background(), fakeMsg{}))

	assert.Equal(t, 0, fc.Closes, "nothing was opened, so nothing to close")
}

func TestPerCallNATSTaskQueue_Enqueue_ConnectsEachCall(t *testing.T) {
	js := &fakeJS{}
	fc := &natsconntest.Fake{JS: js}
	q := NewPerCallNATSTaskQueue(fc.Connect)

	assert.NoError(t, q.Enqueue(context.Background(), fakeMsg{}))
	assert.NoError(t, q.Enqueue(context.Background(), fakeMsg{}))

	assert.Equal(t, 2, fc.Connects)
	assert.Equal(t, 2, fc.Closes)
}

func TestNATSTaskQueue_Enqueue_UsesSharedJetStream(t *testing.T) {
	js := &fakeJS{}
	q := NewNATSTaskQueue(js)

	assert.NoError(t, q.Enqueue(context.Background(), fakeMsg{}))
	assert.Equal(t, []string{"fake.type"}, js.published)
}

func TestPerCallNATSTaskQueue_AsyncEnqueue_DetachesCancellation(t *testing.T) {
	for _, tt := range []struct {
		name       string
		publishErr error
		wait       bool
	}{
		{name: "success"},
		{name: "publish error", publishErr: errors.New("publish failed")},
		{name: "timeout", wait: true},
	} {
		t.Run(tt.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				type requestKey struct{}
				parent := trace.NewSpanContext(trace.SpanContextConfig{
					TraceID: trace.TraceID{1}, SpanID: trace.SpanID{2}, TraceFlags: trace.FlagsSampled,
				})
				ctx := trace.ContextWithSpanContext(context.WithValue(t.Context(), requestKey{}, "request"), parent)
				ctx, cancel := context.WithTimeout(ctx, time.Second)
				cancel()
				started := time.Now()
				closed := make(chan struct{})
				js := &fakeJS{publishErr: tt.publishErr, onPublish: func(ctx context.Context) error {
					assert.NoError(t, ctx.Err(), "request cancellation must not abort async publish")
					assert.Equal(t, "request", ctx.Value(requestKey{}))
					assert.Equal(t, parent, trace.SpanContextFromContext(ctx))
					deadline, ok := ctx.Deadline()
					assert.True(t, ok)
					assert.Equal(t, started.Add(5*time.Second), deadline)
					if tt.wait {
						<-ctx.Done()
						assert.ErrorIs(t, ctx.Err(), context.DeadlineExceeded)
						return ctx.Err()
					}
					return nil
				}}
				connects, closes := 0, 0
				q := NewPerCallNATSTaskQueue(func(ctx context.Context) (jetstream.JetStream, func(), error) {
					assert.NoError(t, ctx.Err())
					assert.Equal(t, "request", ctx.Value(requestKey{}))
					connects++
					return js, func() { closes++; close(closed) }, nil
				})

				q.AsyncEnqueue(ctx, fakeMsg{})
				synctest.Wait()
				if tt.wait {
					assert.Equal(t, 0, closes)
					time.Sleep(5 * time.Second)
				}
				<-closed
				synctest.Wait()
				assert.Equal(t, 1, connects)
				assert.Equal(t, 1, closes)
				if tt.publishErr == nil && !tt.wait {
					assert.Equal(t, []string{"fake.type"}, js.published)
				}
			})
		})
	}
}
