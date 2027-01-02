package tailscale

import (
	"bufio"
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"slices"
	"time"
)

const (
	// Where you make an access token, and can delete it.
	keysPage = "https://console.tailscale.com/admin/settings/keys"
	// The token that you lent is deleted also after Ctrl-C.
	cleanUpWithin = time.Minute
)

// request is one line from the wizard. infra/lib/tailscale.py writes it.
type request struct {
	Do string `json:"do"`
	// Each command needs only some of these.
	Token    string   `json:"token"`
	Device   string   `json:"device"`
	ID       string   `json:"id"`
	Names    []string `json:"names"`
	Projects []string `json:"projects"`
}

// reply is either an answer or a problem.
type reply struct {
	Answer  any    `json:"answer"`
	Problem string `json:"problem,omitempty"`
	// LacksRight is for a key that works, but not for this.
	LacksRight bool `json:"lacks_right"`
}

// conversation is with one run of the wizard. So macOS asks you for the key only once, and neither the
// key nor its token ever leave this program.
type conversation struct {
	*Tailnet
	// What was shown to you last.
	shown *plan
	// Nil if nobody signs in.
	approval *approval
	// Nil if you lent nothing.
	lent *lent
}

type command func(*conversation, context.Context, request) (any, error)

var commands = map[string]command{
	"has key":     (*conversation).hasKey,
	"look at key": (*conversation).lookAtKey,
	"delete key":  action((*conversation).deleteKey),

	"lend":      action((*conversation).takeToken),
	"has tag":   (*conversation).hasTag,
	"add tag":   action((*conversation).addTag),
	"make key":  (*conversation).makeKey,
	"give back": (*conversation).giveBack,

	"names are on":  (*conversation).areNamesOn,
	"turn on names": action((*conversation).turnOnNames),

	"plan":   (*conversation).showPlan,
	"apply":  action((*conversation).applyShown),
	"update": action((*conversation).update),
	"trust":  action((*conversation).trust),
	"close":  action((*conversation).close),

	"expect server":    (*conversation).expectServer,
	"expect project":   (*conversation).expectProject,
	"approve earlier":  action((*conversation).approveEarlier),
	"approve newcomer": (*conversation).approveNewcomer,
	"find devices":     (*conversation).findDevices,
	"remove devices":   action((*conversation).removeDevices),
}

func action(do func(*conversation, context.Context, request) error) command {
	return func(c *conversation, ctx context.Context, asked request) (any, error) { return nil, do(c, ctx, asked) }
}

// Serve answers the wizard, one line for each of its lines, until it ends. Problems hears what you have
// to do yourself if the wizard is gone by then.
func (t *Tailnet) Serve(ctx context.Context, asks io.Reader, says, problems io.Writer) error {
	// What is going on ends with the wizard.
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	lines := make(chan []byte)
	go func() {
		defer stop()
		for reader := bufio.NewScanner(asks); reader.Scan(); {
			select {
			case lines <- slices.Clone(reader.Bytes()):
			case <-ctx.Done():
				return
			}
		}
	}()
	talk := &conversation{Tailnet: t}
	defer talk.end(ctx, problems)
	for {
		select {
		case <-ctx.Done():
			return nil
		case line := <-lines:
			if err := json.MarshalWrite(says, talk.answer(ctx, line)); err != nil {
				return err
			}
			if _, err := io.WriteString(says, "\n"); err != nil {
				return err
			}
		}
	}
}

// end is for a wizard that stopped in the middle.
func (c *conversation) end(ctx context.Context, problems io.Writer) {
	if c.lent == nil {
		return
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), cleanUpWithin)
	defer cancel()
	if err := c.lent.giveBack(ctx); err != nil {
		_, _ = fmt.Fprintf(problems, "\nDelete the access token yourself, on %s\n", keysPage)
		return
	}
	_, _ = fmt.Fprintln(problems, "\nThe access token no longer works.")
}

func (c *conversation) answer(ctx context.Context, line []byte) reply {
	var asked request
	// The line can hold your access token, so the reason must not reach the message.
	if json.Unmarshal(line, &asked, json.RejectUnknownMembers(true)) != nil {
		return reply{Problem: "the wizard sent something that this program doesn't know"}
	}
	do, isKnown := commands[asked.Do]
	if !isKnown {
		return reply{Problem: fmt.Sprintf("the wizard wants to %q, which this program doesn't know", asked.Do)}
	}
	found, err := do(c, ctx, asked)
	if err != nil {
		return reply{Problem: err.Error(), LacksRight: errors.Is(err, errNotAllowed)}
	}
	return reply{Answer: found}
}
