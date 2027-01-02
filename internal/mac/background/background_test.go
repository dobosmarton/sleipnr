package background

import (
	"context"
	"encoding/json/v2"
	"errors"
	"io/fs"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"
	"testing/synctest"
	"time"
)

var program = Program{"sleipnr.test", []string{"/bin/echo", "a & b"}, "test.log", map[string]string{"PATH": "/bin", "CODE": "1"}}

// What macOS says about one program that starts and ends at once.
const obedient = `case $1 in bootstrap) touch started ;; bootout) rm started ;; print) [ -f started ] ;; esac`

// fake never asks macOS to start anything. This script hears it instead, in a folder of its own.
func fake(t *testing.T, script string) (_ Programs, asked func() []string) {
	t.Helper()
	if runtime.GOOS != "darwin" {
		t.Skip("macOS keeps the programs running")
	}
	home := t.TempDir()
	programs := Of(home)
	programs.Launchctl = filepath.Join(home, "launchctl")
	heard := filepath.Join(home, "heard")
	if err := os.WriteFile(programs.Launchctl, []byte("#!/bin/sh\ncd '"+home+"'\necho \"$*\" >> heard\n"+script), 0o700); err != nil {
		t.Fatal(err)
	}
	return programs, func() []string {
		text, err := os.ReadFile(heard)
		if err != nil {
			t.Error(err)
		}
		return strings.Split(strings.TrimSpace(string(text)), "\n")
	}
}

func TestItStartsWithTheMacAndAgainAfterItEnds(t *testing.T) {
	programs, asked := fake(t, obedient)
	if err := programs.Install(t.Context(), program); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(programs.Folder, "sleipnr.test.plist")
	text, err := exec.CommandContext(t.Context(), "/usr/bin/plutil", "-convert", "json", "-o", "-", file).Output()
	if err != nil {
		t.Fatal(err)
	}
	var got settings
	if err := json.Unmarshal(text, &got, json.RejectUnknownMembers(true)); err != nil {
		t.Fatal(err)
	}
	if !got.RunAtLoad || !got.KeepAlive || got.Label != program.Label || !slices.Equal(got.Command, program.Command) ||
		got.Problems != filepath.Join(programs.Logs, "test.log") || !maps.Equal(got.Environment, program.Environment) {
		t.Errorf("got %+v", got)
	}
	name := domain() + "/sleipnr.test"
	expected := []string{"bootout " + name, "print " + name, "bootstrap " + domain() + " " + file}
	if heard := asked(); !slices.Equal(heard, expected) {
		t.Errorf("macOS heard %q", heard)
	}
}

func TestMacOSGetsAMomentToLetGoOfTheOldOne(t *testing.T) {
	programs, asked := fake(t, `[ "$1" = bootstrap ] && [ "$(grep -c bootstrap heard)" -gt 1 ]`)
	if err := programs.Install(t.Context(), program); err != nil || len(asked()) != 4 {
		t.Errorf("got %v after %q", err, asked())
	}
}

func TestItDoesNotWaitForever(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		started := time.Now()
		err := soon(t.Context(), func() (bool, error) { return false, nil })
		if err == nil || time.Since(started) != tries*time.Second {
			t.Errorf("got %v after %s", err, time.Since(started))
		}
	})
}

func TestOneThatDoesNotStartKeepsNobodyWaiting(t *testing.T) {
	programs, _ := fake(t, "exit 1")
	ctx, stop := context.WithCancelCause(t.Context())
	enough := errors.New("enough")
	stop(enough)
	if err := programs.start(ctx, program.Label); !errors.Is(err, enough) {
		t.Errorf("got %v", err)
	}
}

func TestOnlyOneThatRunsWithTheseSettingsNeedsNothing(t *testing.T) {
	programs, _ := fake(t, obedient)
	expect := func(what string, program Program, expected State) {
		t.Helper()
		if state, err := programs.Look(t.Context(), program); err != nil || state != expected {
			t.Errorf("%s: got %s, %v", what, state, err)
		}
	}
	expect("nothing yet", program, Absent)
	if err := programs.Install(t.Context(), program); err != nil {
		t.Fatal(err)
	}
	expect("just installed", program, Running)
	other := program
	other.Environment = map[string]string{"PATH": "/bin", "CODE": "2"}
	expect("other code", other, Outdated)
	if err := os.Remove(filepath.Join(filepath.Dir(programs.Launchctl), "started")); err != nil {
		t.Fatal(err)
	}
	expect("it ended", program, Outdated)
}

func TestTheBackgroundGetsNoProgramOfGoRun(t *testing.T) {
	programs, _ := fake(t, "")
	temporary := program
	temporary.Command = []string{"/var/folders/go-build123/b001/exe/sleipnr", "files"}
	if err := programs.Install(t.Context(), temporary); err == nil || !strings.Contains(err.Error(), "build/") {
		t.Errorf("got %v", err)
	}
	if left, err := os.ReadDir(programs.Folder); !errors.Is(err, fs.ErrNotExist) {
		t.Errorf("got %v, %v", left, err)
	}
}

func TestTheCodeOfAProgramChangesWithIt(t *testing.T) {
	path := filepath.Join(t.TempDir(), "program")
	var codes []string
	for _, contents := range []string{"one", "two", "one"} {
		if err := os.WriteFile(path, []byte(contents), 0o600); err != nil {
			t.Fatal(err)
		}
		code, err := CodeOf(path)
		if err != nil {
			t.Fatal(err)
		}
		codes = append(codes, code)
	}
	if codes[0] == codes[1] || codes[0] != codes[2] {
		t.Errorf("got %q", codes)
	}
}

func TestRemovingLeavesNothing(t *testing.T) {
	programs, _ := fake(t, obedient)
	if err := programs.Install(t.Context(), program); err != nil {
		t.Fatal(err)
	}
	for range 2 { // the second time, there is none
		if err := programs.Remove(t.Context(), program.Label); err != nil {
			t.Fatal(err)
		}
		if left, err := os.ReadDir(programs.Folder); err != nil || len(left) != 0 {
			t.Errorf("got %v, %v", left, err)
		}
	}
}

// Without its file, nobody would know that it still runs.
func TestOneThatStillRunsKeepsItsFile(t *testing.T) {
	enough := errors.New("enough")
	for name, waits := range map[string]time.Duration{"stopped before macOS was asked": 0, "macOS does not end it": 300 * time.Millisecond} {
		t.Run(name, func(t *testing.T) {
			programs, _ := fake(t, `[ "$1" != bootout ] || [ ! -f started ] || exit 5; `+obedient)
			if err := programs.Install(t.Context(), program); err != nil {
				t.Fatal(err)
			}
			ctx, stop := context.WithTimeoutCause(t.Context(), waits, enough)
			defer stop()
			if err := programs.Remove(ctx, program.Label); !errors.Is(err, enough) {
				t.Errorf("got %v", err)
			}
			if left, err := os.ReadDir(programs.Folder); err != nil || len(left) != 1 {
				t.Errorf("got %v, %v", left, err)
			}
		})
	}
}
