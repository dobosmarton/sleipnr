package check

import (
	"slices"
	"strconv"
	"strings"
	"testing"
)

// Both parts are real here, as on a server: the site that opens, and the shell that looks for it.
func TestASiteOpensForTheShellAndEnds(t *testing.T) {
	first, end, err := openSite(t.Context(), []string{"python3", "-c", site})
	if err != nil {
		t.Fatal(err)
	}
	port, err := strconv.Atoi(strings.TrimSpace(first))
	if err != nil {
		t.Fatal(err)
	}
	here := actor{run: withoutTimeout}
	for _, address := range []string{"127.0.0.1", "::1", "localhost"} {
		if err := here.works(t.Context(), connection(3, address, port)...); err != nil {
			t.Errorf("got %v", err)
		}
	}
	end()
	if err := here.fails(t.Context(), connection(3, "127.0.0.1", port)...); err != nil {
		t.Errorf("it is still open: %v", err)
	}
}

func TestASiteThatDoesNotOpenIsSaid(t *testing.T) {
	for _, command := range [][]string{{"false"}, {"no-such-command"}, {"printf", "4000"}} {
		if _, _, err := openSite(t.Context(), command); err == nil {
			t.Errorf("%q opened", command)
		}
	}
}

func TestAllConnectionsAreTriedFromAllPlaces(t *testing.T) {
	f := newFakeServer(t)
	f.open["in p2: localhost"] = true
	lines, _ := f.check()
	expected := []string{"no project reaches the server's own ports", "p1's sites open only in p1"}
	if !slices.Equal(lines["FAIL"], expected) {
		t.Errorf("got %q", lines["FAIL"])
	}
}
