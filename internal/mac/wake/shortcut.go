package wake

import (
	"bytes"
	"context"
	_ "embed"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/plist"
	"github.com/dobosmarton/sleipnr/internal/mac/private"
	"github.com/dobosmarton/sleipnr/internal/mac/progress"
)

const (
	shortcutName = "Sleipnr Wake"
	// Seen on an iPhone: the first tap after a change still used the old list, and iOS asks once for
	// each new address. While it asks, nothing wakes, so this must happen before you need it.
	oldListHint  = "The first tap can still use an old list. Wait a minute and tap again."
	signedWithin = time.Minute
)

// It reads the list of servers, stops if there is none, and calls every server in it. Apple gets a copy
// when it signs the shortcut, so it has no address and no secret.
//
//go:embed shortcut.json
var shortcut []byte

// Shortcuts are the programs of macOS for them.
type Shortcuts struct{ Shortcuts, Open string }

// OfMacOS are the real ones.
var OfMacOS = Shortcuts{"/usr/bin/shortcuts", "/usr/bin/open"}

// has is about this Mac. iCloud then brings it to the iPhone.
func (s Shortcuts) has(ctx context.Context) (bool, error) {
	said, err := exec.CommandContext(ctx, s.Shortcuts, "list").Output() //nolint:gosec // it is Apple's, or one of a test
	if err != nil {
		return false, fmt.Errorf("Shortcuts did not say what it has: %w", err)
	}
	return slices.Contains(strings.Split(string(said), "\n"), shortcutName), nil
}

// offer opens it in the Shortcuts app, where you add it. It takes its name from the file.
func (s Shortcuts) offer(ctx context.Context, says io.Writer) error {
	// The app reads it when this program may have ended, so it stays there until macOS cleans up.
	folder, err := os.MkdirTemp("", "sleipnr-")
	if err != nil {
		return err
	}
	draft, signed := filepath.Join(folder, "draft.shortcut"), filepath.Join(folder, shortcutName+".shortcut")
	binary, err := plist.Binary(ctx, shortcut)
	if err != nil {
		return err
	}
	if err := private.Replace(draft, binary); err != nil {
		return err
	}
	if err := s.sign(ctx, says, draft, signed); err != nil {
		return err
	}
	if err := exec.CommandContext(ctx, s.Open, signed).Run(); err != nil { //nolint:gosec // it is Apple's, or one of a test
		return fmt.Errorf("the Shortcuts app did not open: %w", err)
	}
	return nil
}

func (s Shortcuts) sign(ctx context.Context, says io.Writer, draft, signed string) error {
	defer progress.Working(says, "Apple is signing the shortcut")()
	ctx, cancel := context.WithTimeout(ctx, signedWithin)
	defer cancel()
	sign := exec.CommandContext(ctx, s.Shortcuts, "sign", "--mode", "anyone", "--input", draft, "--output", signed) //nolint:gosec // it is Apple's, or one of a test
	if said, err := sign.CombinedOutput(); err != nil {
		return fmt.Errorf("Shortcuts did not work: %w %s", err, bytes.TrimSpace(said))
	}
	return nil
}
