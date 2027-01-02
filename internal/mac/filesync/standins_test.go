package filesync

import (
	"os"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

func TestTheServerCanGetAKeyOfItsOwn(t *testing.T) {
	p := filled(t)
	p.mac.write(".env.sleipnr", "limited")
	p.expectSync(5, 0)
	p.server.expect(".env", "limited")
	p.mac.expect(".env", ".env 1")
	p.server.expectNothingAt(".env.sleipnr")
}

func TestALimitedKeyThatIsGoneNeverBringsTheFullOne(t *testing.T) {
	p := filled(t)
	p.mac.write(".env.sleipnr", "limited")
	p.expectSync(5, 0)
	p.mac.remove(".env.sleipnr")
	p.mac.write(".env", "full and new")
	for range 2 {
		if result := p.expectSync(4, 0, ".env"); !strings.Contains(result.Refused[".env"], "is gone") {
			t.Errorf("got %v", result)
		}
	}
	p.server.expect(".env", "limited")
	p.expectTold("app: .env isn't synced: .env.sleipnr is gone")
	noError(t, AllowFullKeys(t.Context(), p.files, "p1", "app"))
	p.expectSync(5, 0)
	p.server.expect(".env", "full and new")
}

func TestALimitedKeyThatCanNotBeUsedDoesNotCountAsNone(t *testing.T) {
	for reason, spoil := range map[string]func(side){
		"is a link": func(mac side) {
			mac.write("limited", "limited")
			noError(t, os.Symlink("limited", mac.path(".env.sleipnr")))
		},
		"or a folder": func(mac side) { noError(t, os.Mkdir(mac.path(".env.sleipnr"), 0o700)) },
		"too large": func(mac side) {
			mac.write(".env.sleipnr", "")
			noError(t, os.Truncate(mac.path(".env.sleipnr"), sharing.MaxOneWayBytes+1))
		},
	} {
		p := connected(t, app(t))
		p.mac.write(".env", "full")
		spoil(p.mac)
		for _, result := range []Result{p.compare(), p.sync(), p.compare()} {
			if !strings.Contains(result.Refused[".env"], reason) {
				t.Errorf("%s: got %v", reason, result)
			}
		}
		p.server.expectNothingAt(".env")
	}
}

// The server could end the connection every time, right after it got the limited key.
func TestALimitedKeyStaysLimitedAfterAProblem(t *testing.T) {
	p := filled(t)
	p.mac.write(".env.sleipnr", "limited")
	p.mac.write("notes/z.md", "z")
	p.syncUntil(1)
	p.server.expect(".env", "limited")
	p.mac.remove(".env.sleipnr")
	p.expectSync(5, 0, ".env")
	p.server.expect(".env", "limited")
}

// After a power cut, this Mac would otherwise not know it.
func TestALimitedKeyIsNotSentBeforeItIsRemembered(t *testing.T) {
	p := filled(t)
	p.mac.write(".env.sleipnr", "limited")
	var known []string
	p.connection.requests = overheard{p.connection.requests, func(request string) error {
		if !strings.Contains(request, `"do":"put"`) {
			return nil
		}
		last, err := p.store().Recall()
		known = last.StandIns
		return err
	}}
	p.expectSync(5, 0)
	if !slices.Equal(known, []string{".env"}) {
		t.Errorf("when it was sent, this Mac knew %q", known)
	}
}

func TestALimitedKeyThatIsJustBeingWrittenWaits(t *testing.T) {
	p := connected(t, app(t))
	p.mac.write(".env", "full")
	p.mac.writeNow(".env.sleipnr", "half")
	p.expectSync(0, 1)
	p.server.expectNothingAt(".env")
	p.mac.write(".env.sleipnr", "limited")
	p.expectSync(1, 0)
	p.server.expect(".env", "limited")
}

// What is behind the link says nothing. Afterwards, it goes on as before.
func TestALinkOnTheWayDoesNotCountAsALimitedKey(t *testing.T) {
	for _, hasLimited := range []bool{false, true} {
		p := filled(t)
		p.configureKeys("keys/one")
		if hasLimited {
			p.mac.write("keys/one.sleipnr", "limited")
		}
		p.expectSync(5, 0)
		moved := p.mac.moveAway("keys")
		expected := []string{"keys/one"}
		for range 2 {
			p.expectSync(4, 0, expected...)
		}
		p.mac.remove("keys")
		noError(t, os.Rename(moved, p.mac.path("keys")))
		p.expectSync(5, 0)
		contents := map[bool]string{false: "keys/one 1", true: "limited"}[hasLimited]
		p.server.expect("keys/one", contents)
	}
}

// Somebody moves the folder away, and deletes the limited key there.
func TestALimitedKeyThatIsGoneBehindALinkDoesNotBringTheFullOne(t *testing.T) {
	p := filled(t)
	p.configureKeys("keys/one")
	p.mac.write("keys/one.sleipnr", "limited")
	p.expectSync(5, 0)
	moved := p.mac.moveAway("keys")
	p.expectSync(4, 0, "keys/one")
	p.mac.remove("keys")
	noError(t, os.Rename(moved, p.mac.path("keys")))
	p.mac.remove("keys/one.sleipnr")
	p.expectSync(4, 0, "keys/one")
	p.server.expect("keys/one", "limited")
}
