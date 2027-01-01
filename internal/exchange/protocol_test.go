package exchange

import (
	"bufio"
	"errors"
	"io"
	"strings"
	"testing"
)

func TestTheMacLeavesBetweenTwoMessages(t *testing.T) {
	if _, err := receive(bufio.NewReader(strings.NewReader(""))); !errors.Is(err, io.EOF) {
		t.Errorf("got %v", err)
	}
}

func TestWhatBreaksOffIsAnError(t *testing.T) {
	home := home(t, appOnly)
	for _, requests := range []string{
		`{"do":"look"}`,
		`{"do":"look"`,
		"\n",
		"[]\n",
		"{\"do\":\"\xff\"}\n",
		`{"do":"put","folder":"app","name":"notes/a.md","size":3,"modified":0}` + "\nne",
		`{"do":"put","folder":"app","name":"notes/a.md","size":3,"modified":0}` + "\n",
	} {
		if got, err := ask(home, requests); err == nil || errors.Is(err, io.EOF) || got != "" {
			t.Errorf("%q: got %q, %v", requests, got, err)
		}
	}
	expectContents(t, home+"/work/app/notes/a.md", "a")
}

func TestALineHasItsLimit(t *testing.T) {
	home := home(t, `{}`)
	start, end := `{"do":"look","name":"`, `"}`+"\n"
	longest := start + strings.Repeat("x", 4<<20-len(start)-len(end)) + end
	expectAnswer(t, home, longest, `{"folders":{}}`+"\n")
	expectRefusal(t, home, "{ "+longest[1:], "too long")
}

func TestAnAnswerSaysNothingAsAnEmptyList(t *testing.T) {
	home := home(t, `{"app": {"to_server": [], "both_ways": []}}`)
	write(t, home+"/work/app/.git/sleipnr-id", "1")
	expectAnswer(t, home, `{"do":"look"}`+"\n", `{"folders":{"app":{"id":"1","to_server":[],"both_ways":[],`+
		`"files":{},"missing":[],"links":[],"left_out":{}}}}`+"\n")
}
