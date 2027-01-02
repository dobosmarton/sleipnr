// Package notice shows a message from a program in the background, as a notification of macOS.
package notice

import (
	"context"
	"os/exec"
	"time"
)

const shownWithin = 5 * time.Second

// The text is an argument, so a file name in it can never become a part of the script.
const script = `
on run arguments
    display notification (item 1 of arguments) with title "Sleipnr"
end run
`

// Show does nothing if macOS can't show it. No sync should stop or wait because of that. It also shows
// what happened right before the program was told to end.
func Show(ctx context.Context, text string) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), shownWithin)
	defer cancel()
	_ = exec.CommandContext(ctx, "/usr/bin/osascript", "-e", script, text).Run() //nolint:gosec // the text is an argument, and no part of the script
}
