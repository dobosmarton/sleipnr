// Command sleipnr is everything of Sleipnr that runs on the Mac. So far, that is the sync of shared
// files. The rest is still in infra/.
package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
)

const usage = `Keep the shared files of a project the same on this Mac and on the server.

  sleipnr files once    private/dev1.json p1   sync now, and say what is the same
  sleipnr files compare private/dev1.json p1   only look, and change nothing
  sleipnr files watch   private/dev1.json p1   go on until Ctrl-C; macOS runs this in the background

To choose which files are shared, run ./sleipnr files. It also uses these, and -json after once and
compare:

  sleipnr files start-over      private/dev1.json p1       before the server gets an older disk
  sleipnr files allow-full-keys private/dev1.json p1 app   after you saw which keys of app are sent`

const (
	failed   = 1
	wrongUse = 2
)

var errUse = errors.New(usage) //nolint:staticcheck // it is the help, and not a part of a sentence

func main() {
	// A sync that is told to stop ends its connection, and leaves nothing behind.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	code := run(ctx, os.Args[1:], os.Stdout, os.Stderr)
	stop()
	os.Exit(code)
}

func run(ctx context.Context, arguments []string, says, problems io.Writer) int {
	err := errUse
	if len(arguments) > 1 && arguments[0] == "files" {
		err = files(ctx, arguments[1], arguments[2:], says, problems)
	}
	if err == nil {
		return 0
	}
	_, _ = fmt.Fprintln(problems, err)
	if errors.Is(err, errUse) {
		return wrongUse
	}
	return failed
}
