package exchange

import (
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// listen answers one connection, and has what arrived there.
func listen(t *testing.T, answer string) (Door, <-chan string) {
	t.Helper()
	folder, err := os.MkdirTemp("", "files") //nolint:usetesting // t.TempDir is too long for the address of a socket
	noError(t, err)
	t.Cleanup(func() { _ = os.RemoveAll(folder) })
	place := filepath.Join(folder, "exchange")
	exchange, err := net.Listen("unix", place)
	noError(t, err)
	t.Cleanup(func() { _ = exchange.Close() })
	arrived := make(chan string, 1)
	go func() {
		defer close(arrived)
		connection, err := exchange.Accept()
		if err != nil {
			return // the test is over
		}
		defer func() { _ = connection.Close() }()
		_, _ = io.WriteString(connection, answer)
		if answer == "" {
			requests, _ := io.ReadAll(connection)
			arrived <- string(requests)
		}
	}()
	return Door{place}, arrived
}

func pipe(t *testing.T) (out, in *os.File) {
	t.Helper()
	out, in, err := os.Pipe()
	noError(t, err)
	t.Cleanup(func() { _, _ = out.Close(), in.Close() })
	return out, in
}

func TestTheDoorPassesOnEveryRequest(t *testing.T) {
	door, arrived := listen(t, "")
	requests, mac := pipe(t)
	go func() {
		_, _ = io.WriteString(mac, strings.Repeat("x", 300_000))
		_ = mac.Close()
	}()
	noError(t, door.PassOn(t.Context(), requests, io.Discard))
	if got := <-arrived; len(got) != 300_000 {
		t.Errorf("%d bytes arrived", len(got))
	}
}

func TestTheDoorClosesWhenTheExchangeHasSaidEverything(t *testing.T) {
	door, _ := listen(t, "from the exchange")
	open, _ := pipe(t)
	var answers strings.Builder
	noError(t, door.PassOn(t.Context(), open, &answers))
	if answers.String() != "from the exchange" {
		t.Errorf("got %q", answers.String())
	}
}

func TestTheDoorOpensNoTerminal(t *testing.T) {
	terminal, err := os.OpenFile("/dev/ptmx", os.O_RDWR, 0)
	noError(t, err)
	t.Cleanup(func() { _ = terminal.Close() })
	door, _ := listen(t, "from the exchange")
	var answers strings.Builder
	err = door.PassOn(t.Context(), terminal, &answers)
	if err == nil || !strings.Contains(err.Error(), "opens no terminal") || answers.Len() > 0 {
		t.Errorf("got %q, %v", answers.String(), err)
	}
}

// Programs in the background often start others like this.
func TestNothingAtAllIsNoTerminal(t *testing.T) {
	nothing, err := os.Open(os.DevNull)
	noError(t, err)
	t.Cleanup(func() { _ = nothing.Close() })
	door, _ := listen(t, "from the exchange")
	noError(t, door.PassOn(t.Context(), nothing, io.Discard))
}

func TestEachAccountHasItsOwnDoor(t *testing.T) {
	if door := doorOf("p1-files"); door.Place != "/run/sleipnr-files/p1/exchange" {
		t.Errorf("got %q", door.Place)
	}
	if _, err := OwnDoor(); err != nil {
		t.Error(err)
	}
}
