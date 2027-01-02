package filesync

import (
	"context"
	"errors"
	"fmt"
	"io"
	"slices"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

const (
	lookEvery     = 3 * time.Second
	tryAgainAfter = 15 * time.Second
	// An agent could otherwise send you thousands of notifications.
	mostNews = 3
)

// Connector lets do run with a connection to the server.
type Connector func(ctx context.Context, do func(*Connection) error) error

// Watch goes on until the context ends. It never wakes the server and asks you nothing. While the
// server sleeps, it waits. What you should know goes to tell.
func (p *Project) Watch(ctx context.Context, connect Connector, tell func(string), log io.Writer) {
	problems := problems{project: p.name, log: log}
	for ctx.Err() == nil {
		err := connect(ctx, func(server *Connection) error { return p.syncAgainAndAgain(ctx, server, tell, &problems) })
		if ctx.Err() == nil && !errors.Is(err, tailnet.ErrNotAwake) {
			problems.tell(err)
		}
		pause(ctx, tryAgainAfter)
	}
}

// syncAgainAndAgain ends with an error when the server goes to sleep. After any other problem it goes
// on, because that can be about one folder only.
func (p *Project) syncAgainAndAgain(
	ctx context.Context, server *Connection, tell func(string), problems *problems,
) error {
	for ctx.Err() == nil {
		report, err := p.Sync(ctx, server)
		for _, news := range firstOf(report.News) {
			tell(news)
		}
		if errors.Is(err, errBrokeOff) || ctx.Err() != nil {
			return err
		}
		problems.tell(err)
		pause(ctx, lookEvery)
	}
	return nil
}

func firstOf(news []string) []string {
	if len(news) <= mostNews {
		return news
	}
	more := fmt.Sprintf("And %d more. Run ./sleipnr files to see what isn't synced.", len(news)-mostNews)
	return append(slices.Clone(news[:mostNews]), more)
}

// problems has each in the log only once, until there is another one.
type problems struct {
	project, last string
	log           io.Writer
}

func (p *problems) tell(err error) {
	if err == nil || err.Error() == p.last {
		return
	}
	p.last = err.Error()
	_, _ = fmt.Fprintf(p.log, "%s: %s\n", p.project, p.last)
}

// pause is shorter if the program should end.
func pause(ctx context.Context, duration time.Duration) {
	select {
	case <-ctx.Done():
	case <-time.After(duration):
	}
}
