package memory

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/private"
)

const (
	// It lies between the folders of the project, and none of them starts with a dot.
	lockName = ".lock"
	askEvery = 100 * time.Millisecond
)

// OneAtATime waits for its turn with this folder, or until the context ends. The wizard and the
// background program could otherwise sync the same project at the same time.
func OneAtATime(ctx context.Context, folder string, do func() error) (err error) {
	if err := os.MkdirAll(folder, private.FolderMode); err != nil {
		return err
	}
	lock, err := os.OpenFile(filepath.Join(folder, lockName), os.O_CREATE|os.O_WRONLY, private.Mode)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, lock.Close()) }() // which also unlocks it
	if err := waitFor(ctx, lock); err != nil {
		return err
	}
	return do()
}

// waitFor asks again and again. The system could also do the waiting, but then Ctrl-C would do
// nothing.
func waitFor(ctx context.Context, lock *os.File) error {
	for {
		err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB)
		if !errors.Is(err, syscall.EWOULDBLOCK) {
			return err
		}
		select {
		case <-ctx.Done():
			return context.Cause(ctx)
		case <-time.After(askEvery):
		}
	}
}
