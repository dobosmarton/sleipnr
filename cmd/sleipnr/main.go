// Command sleipnr is everything of Sleipnr that runs on the Mac. So far, that is the sync of shared
// files, waking a server, and what its tailnet allows. The rest is still in infra/, and uses this.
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

  sleipnr files start           private/dev1.json p1       from now on, sync in the background
  sleipnr files stop            private/dev1.json p1       stop doing that
  sleipnr files background      private/dev1.json p1       absent, outdated or running
  sleipnr files start-over      private/dev1.json p1       before the server gets an older disk
  sleipnr files allow-full-keys private/dev1.json p1 app   after you saw which keys of app are sent

Wake a paused server when you open Rex, without signing in to AWS.

  sleipnr wake plan    private/dev1.json   show what AWS would change; changes nothing
  sleipnr wake apply   private/dev1.json   create or update the wake function in AWS
  sleipnr wake renew   private/dev1.json   the same with a new secret; the old one stops working
  sleipnr wake phone   private/dev1.json   update the iPhone's list, and offer the shortcut if it is missing
  sleipnr wake watch   private/dev1.json   from now on, wake the server when Rex opens on this Mac
  sleipnr wake unwatch private/dev1.json   stop doing that
  sleipnr wake now     private/dev1.json   wake the server

To set all of this up, run ./sleipnr setup. It uses these too, and ./sleipnr remove uses the last two:

  sleipnr wake missing-on-mac   private/dev1.json   what this Mac still needs to wake the server
  sleipnr wake missing-on-phone private/dev1.json   what iCloud still has to bring to the iPhone
  sleipnr wake missing-call     private/dev1.json   whether the iPhone called in the last 30 days
  sleipnr wake remains          private/dev1.json   whether there is anything to remove
  sleipnr wake remove           private/dev1.json   take everything away that could wake the server

Decide which device may reach what in the tailnet. macOS asks you for the key.

  sleipnr tailnet show  private/dev1.json   print the rules; no network, no key
  sleipnr tailnet plan  private/dev1.json   compare with Tailscale; changes nothing
  sleipnr tailnet apply private/dev1.json   make Tailscale match
  sleipnr tailnet serve private/dev1.json   for the wizard, which asks it one thing after the other`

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

// places are your folder on this Mac, and where this program is.
type places struct{ home, self string }

func findPlaces() (places, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return places{}, err
	}
	self, err := os.Executable()
	return places{home, self}, err
}

func run(ctx context.Context, arguments []string, says, problems io.Writer) int {
	err := errUse
	switch {
	case len(arguments) < 2:
	case arguments[0] == "files":
		err = files(ctx, arguments[1], arguments[2:], says, problems)
	case arguments[0] == "wake":
		err = wakeUp(ctx, arguments[1], arguments[2:], says)
	case arguments[0] == "tailnet":
		err = changeTailnet(ctx, arguments[1], arguments[2:], streams{os.Stdin, says, problems})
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
