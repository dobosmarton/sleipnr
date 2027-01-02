package filesync

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/memory"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// watchFor lets it run for so long, with a clock that only goes on when everybody waits.
func watchFor(t *testing.T, duration time.Duration, project *Project, connect Connector) (log string) {
	t.Helper()
	_, log = newsWithin(t, duration, project, connect)
	return log
}

func newsWithin(t *testing.T, duration time.Duration, project *Project, connect Connector) (news []string, log string) {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), duration)
	defer cancel()
	var text strings.Builder
	project.Watch(ctx, connect, func(one string) { news = append(news, one) }, &text)
	return news, text.String()
}

func TestItGoesOnAfterAProblemAndLogsEachOnlyOnce(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		tries := 0
		log := watchFor(t, 4*tryAgainAfter-time.Second, &Project{name: "p1"}, func(context.Context, func(*Connection) error) error {
			tries++
			if tries == 3 {
				return errors.New("another one")
			}
			return errors.New("it broke off")
		})
		if tries != 4 || log != "p1: it broke off\np1: another one\np1: it broke off\n" {
			t.Errorf("after %d tries: %q", tries, log)
		}
	})
}

func TestASleepingServerIsLeftAloneWithoutAWord(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		log := watchFor(t, time.Hour, &Project{name: "p1"}, func(context.Context, func(*Connection) error) error {
			return fmt.Errorf("dev1 is paused: %w", tailnet.ErrNotAwake)
		})
		if log != "" {
			t.Errorf("got %q", log)
		}
	})
}

// A problem with the files doesn't end the connection, because it can be about one folder only.
func TestWhileConnectedItLooksAgainAndAgain(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := connected(t, app(t))
		connections := 0
		connect := func(_ context.Context, do func(*Connection) error) error {
			connections++
			return do(p.connection)
		}
		go func() {
			time.Sleep(lookEvery + time.Second)
			noError(t, os.Rename(p.mac.folder, p.mac.folder+" moved"))
			time.Sleep(3 * lookEvery)
			noError(t, os.Rename(p.mac.folder+" moved", p.mac.folder))
			noError(t, os.WriteFile(p.mac.path(".env"), []byte("new"), 0o600))
			noError(t, os.Chtimes(p.mac.path(".env"), longAgo, longAgo))
		}()
		log := watchFor(t, 10*lookEvery, p.project, connect)
		if connections != 1 || strings.Count(log, "\n") != 1 || !strings.Contains(log, "isn't on this Mac") {
			t.Errorf("%d connections, and the log has %q", connections, log)
		}
		p.server.expect(".env", "new")
	})
}

func TestWhenTheServerGoesToSleepItConnectsAgain(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := connected(t, app(t))
		connections := 0
		log := watchFor(t, tryAgainAfter+time.Second, p.project, func(_ context.Context, do func(*Connection) error) error {
			connections++
			p.connection.hangUp()
			return do(p.connection)
		})
		if connections != 2 || strings.Count(log, "broke off") != 1 {
			t.Errorf("%d connections, and the log has %q", connections, log)
		}
	})
}

func TestAnAgentCanNotFloodYouWithNotifications(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := connected(t, app(t))
		for number := range 20 {
			p.server.write(fmt.Sprintf("notes/%d.sh", number), "echo")
		}
		news, log := newsWithin(t, 3*lookEvery, p.project, func(_ context.Context, do func(*Connection) error) error {
			return do(p.connection)
		})
		if len(news) != mostNews+1 || !strings.HasPrefix(news[mostNews], "And 17 more") || log != "" {
			t.Errorf("got %q, and the log has %q", news, log)
		}
	})
}

// To be told to end is no problem, also while it waits for its turn.
func TestItEndsWithoutAWordWhileItWaits(t *testing.T) {
	p := connected(t, app(t))
	noError(t, memory.OneAtATime(t.Context(), p.files.OfProject("p1"), func() error {
		log := watchFor(t, 50*time.Millisecond, p.project, func(_ context.Context, do func(*Connection) error) error {
			return do(p.connection)
		})
		if log != "" {
			t.Errorf("the log has %q", log)
		}
		return nil
	}))
}

func TestAConfigThatIsJustBeingChangedStopsNothing(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := connected(t, app(t))
		source := p.source()
		noError(t, os.WriteFile(filepath.Join(p.files.Folder, "dev1.json"), []byte("{"), 0o600))
		go func() {
			time.Sleep(2*lookEvery + time.Second) // between two looks, or one could find half of it
			p.mac.write(".env", "new")
			p.configure(source)
		}()
		log := watchFor(t, 4*lookEvery, p.project, func(_ context.Context, do func(*Connection) error) error {
			return do(p.connection)
		})
		if strings.Count(log, "is not valid") != 1 {
			t.Errorf("the log has %q", log)
		}
		p.server.expect(".env", "new")
	})
}

func TestItEndsAtOnce(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		started := time.Now()
		watchFor(t, time.Second, &Project{name: "p1"}, func(context.Context, func(*Connection) error) error {
			return tailnet.ErrNotAwake
		})
		if took := time.Since(started); took != time.Second {
			t.Errorf("it took %s", took)
		}
	})
}
