package check

import (
	"context"
	"strings"
	"testing"
	"time"
)

func TestRunningACommand(t *testing.T) {
	for _, one := range []struct {
		script   string
		expected answer
	}{
		{"echo one; echo two >&2", answer{"one\n", "two\n", 0}},
		{"echo one; exit 3", answer{"one\n", "", 3}},
		{"kill -9 $$", answer{"", "", couldNotRun}},
		{"cat; echo $LC_ALL", answer{"C.UTF-8\n", "", 0}},
	} {
		if got := runCommand(t.Context(), []string{"sh", "-c", one.script}); got != one.expected {
			t.Errorf("%s: got %+v", one.script, got)
		}
	}
}

func TestACommandThatIsMissingDidNotRun(t *testing.T) {
	here := actor{run: runCommand}
	for _, command := range [][]string{{"no-such-command"}, {"sh", "-c", "no-such-command"}, {"env", "no-such-command"}} {
		for name, err := range map[string]error{
			"works":     here.works(t.Context(), command...),
			"fails":     here.fails(t.Context(), command...),
			"says":      here.says(t.Context(), "", command...),
			"complains": here.complains(t.Context(), "", command...),
		} {
			if err == nil || !strings.HasSuffix(err.Error(), "can't run") {
				t.Errorf("%s with %q: got %v", name, command, err)
			}
		}
	}
}

func TestACommandThatHangsDidNotRun(t *testing.T) {
	for _, script := range []string{"exec sleep 60", "trap 'kill $!; exit 1' TERM; sleep 60 & wait"} {
		soon, cancel := context.WithTimeout(t.Context(), 300*time.Millisecond)
		if got := runCommand(soon, []string{"sh", "-c", script}); got.code != couldNotRun {
			t.Errorf("%s: got %+v", script, got)
		}
		cancel()
	}
}

func TestACommandThatSaysTooMuchDidNotRun(t *testing.T) {
	for _, script := range []string{"head -c 2000000 /dev/zero", "head -c 2000000 /dev/zero >&2; exit 1"} {
		got := runCommand(t.Context(), []string{"sh", "-c", script})
		if got.code != couldNotRun || len(got.said+got.complained) > mostBytes {
			t.Errorf("%s: got %d", script, got.code)
		}
	}
}

// Otherwise an account that is missing would look like one without rights.
func TestARefusalOnlyCountsIfTheAccountWorks(t *testing.T) {
	broken := actor{run: runCommand, before: []string{"false"}}
	if err := broken.fails(t.Context(), "anything"); err != nil {
		t.Errorf("got %v", err)
	}
	if err := broken.isRefused(t.Context(), "anything"); err == nil {
		t.Error("a broken account looks safe")
	}
	if err := (actor{run: runCommand}).isRefused(t.Context(), "false"); err != nil {
		t.Errorf("got %v", err)
	}
}
