package door

import (
	"bufio"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// startGate answers one connection with this, and has the first line that arrived.
func startGate(t *testing.T, answer string) <-chan string {
	t.Helper()
	folder, err := os.MkdirTemp("", "gate") //nolint:usetesting // t.TempDir is too long for the address of a socket
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(folder) })
	place := filepath.Join(folder, "gate")
	t.Setenv(PlaceVariable, place)
	gate, err := net.Listen("unix", place)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = gate.Close() })
	first := make(chan string, 1)
	go func() {
		defer close(first)
		connection, err := gate.Accept()
		if err != nil {
			return // the test is over
		}
		defer func() { _ = connection.Close() }()
		line, _ := bufio.NewReader(connection).ReadString('\n')
		first <- line
		_, _ = io.WriteString(connection, answer)
	}()
	return first
}

// Git keeps its end open until ours is closed.
func TestItEndsWhenTheGatekeeperHasSaidEverything(t *testing.T) {
	first := startGate(t, "from the gatekeeper")
	open, git := io.Pipe()
	t.Cleanup(func() { _ = git.Close() })
	requests := io.MultiReader(strings.NewReader("capabilities\nconnect git-upload-pack\n"), open)
	var answers strings.Builder
	if err := BringGit(t.Context(), "origin", "me/app:.git", requests, &answers); err != nil {
		t.Fatal(err)
	}
	if answers.String() != "connect\n\n\nfrom the gatekeeper" {
		t.Errorf("Git got %q", answers.String())
	}
	if line := <-first; line != `{"do":"git-upload-pack","repository":"me/app"}`+"\n" {
		t.Errorf("the gatekeeper got %q", line)
	}
}

func TestWithoutAWishNobodyIsAsked(t *testing.T) {
	t.Setenv(PlaceVariable, filepath.Join(t.TempDir(), "none"))
	for _, requests := range []string{"", "\n", "capabilities\n", "capabilities\n\nconnect git-upload-pack\n"} {
		if err := BringGit(t.Context(), "origin", "me/app:.git", strings.NewReader(requests), io.Discard); err != nil {
			t.Errorf("%q: %v", requests, err)
		}
	}
}

func TestNobodyThereIsSaidPlainly(t *testing.T) {
	t.Setenv(PlaceVariable, filepath.Join(t.TempDir(), "none"))
	err := BringGit(t.Context(), "origin", "me/app:.git", strings.NewReader("connect git-upload-pack\n"), io.Discard)
	if err == nil || !strings.HasPrefix(err.Error(), "The gatekeeper can't be reached: ") {
		t.Errorf("got %v", err)
	}
}
