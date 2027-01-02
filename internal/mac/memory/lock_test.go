package memory

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

func TestOnlyOneAtATime(t *testing.T) {
	folder := filepath.Join(t.TempDir(), "p1")
	var isFirstDone atomic.Bool
	second := make(chan bool, 1)
	noError(t, OneAtATime(t.Context(), folder, func() error {
		go func() {
			_ = OneAtATime(t.Context(), folder, func() error { second <- isFirstDone.Load(); return nil })
		}()
		time.Sleep(50 * time.Millisecond)
		isFirstDone.Store(true)
		return nil
	}))
	if !<-second {
		t.Error("the second one didn't wait")
	}
	if details, err := os.Stat(filepath.Join(folder, lockName)); err != nil || details.Mode() != 0o600 {
		t.Errorf("the lock has %v, %v", details.Mode(), err)
	}
}

// The background program can keep it for minutes while it sends a large file.
func TestTheWaitingCanBeStopped(t *testing.T) {
	folder := t.TempDir()
	noError(t, OneAtATime(t.Context(), folder, func() error {
		reason := errors.New("Ctrl-C")
		ctx, stop := context.WithCancelCause(t.Context())
		time.AfterFunc(50*time.Millisecond, func() { stop(reason) })
		err := OneAtATime(ctx, folder, func() error { t.Error("it was not its turn"); return nil })
		if !errors.Is(err, reason) {
			t.Errorf("got %v", err)
		}
		return nil
	}))
}
