// Package background has programs that macOS keeps running, also after a restart. macOS calls them
// launch agents.
package background

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/plist"
	"github.com/dobosmarton/sleipnr/internal/mac/private"
)

const (
	// macOS kills a program that doesn't end by itself, but not at once.
	tries = 30
	// macOS only starts one from this folder that nobody else can write to.
	readable = 0o644
)

// Programs are those of one person on this Mac.
type Programs struct{ Launchctl, Folder, Logs string }

// Of has yours. Home is your folder.
func Of(home string) Programs {
	return Programs{
		Launchctl: "/bin/launchctl",
		Folder:    filepath.Join(home, "Library/LaunchAgents"),
		Logs:      filepath.Join(home, "Library/Logs"),
	}
}

// Program runs in the background. Everybody on this Mac can read its command, so it has no secret.
type Program struct {
	Label   string
	Command []string
	// Log is the name of the file with its problems.
	Log         string
	Environment map[string]string
}

// State is how a program in the background is.
type State string

const (
	// Absent is one that macOS doesn't know.
	Absent State = "absent"
	// Outdated is one with other settings than the code gives it now, or one that doesn't run.
	Outdated State = "outdated"
	// Running is one that needs nothing.
	Running State = "running"
)

// settings have Apple's names.
type settings struct {
	Label     string   `json:"Label"`
	Command   []string `json:"ProgramArguments"`
	RunAtLoad bool     `json:"RunAtLoad"`
	KeepAlive bool     `json:"KeepAlive"`
	Output    string   `json:"StandardOutPath"`
	Problems  string   `json:"StandardErrorPath"`

	Environment map[string]string `json:"EnvironmentVariables,omitempty"`
}

// CodeOf changes with each new build of a program. In the environment of one that goes on for days, it
// makes the older code count as outdated.
func CodeOf(program string) (string, error) {
	contents, err := os.ReadFile(program)
	if err != nil {
		return "", err
	}
	hash := sha256.Sum256(contents)
	return hex.EncodeToString(hash[:]), nil
}

// Look asks macOS about it, and changes nothing.
func (p Programs) Look(ctx context.Context, program Program) (State, error) {
	installed, err := os.ReadFile(p.file(program.Label))
	if errors.Is(err, fs.ErrNotExist) {
		return Absent, nil
	}
	if err != nil {
		return "", err
	}
	wanted, err := p.settingsOf(ctx, program)
	if err != nil {
		return "", err
	}
	isStarted, err := p.isStarted(ctx, program.Label)
	if err != nil {
		return "", err
	}
	if isStarted && bytes.Equal(installed, wanted) {
		return Running, nil
	}
	return Outdated, nil
}

// isStarted is an error after Ctrl-C, because macOS was not asked then.
func (p Programs) isStarted(ctx context.Context, label string) (bool, error) {
	problem := p.launchctl(ctx, "print", domain()+"/"+label)
	return problem == nil, context.Cause(ctx)
}

// Install starts it now and with each start of this Mac. An older one with this label ends.
func (p Programs) Install(ctx context.Context, program Program) error {
	if slices.ContainsFunc(program.Command, isFromGoRun) {
		return errors.New("go run deletes the program later, and the background needs one that stays, so start the one in build/")
	}
	text, err := p.settingsOf(ctx, program)
	if err != nil {
		return err
	}
	if err := p.Remove(ctx, program.Label); err != nil {
		return err
	}
	if err := os.MkdirAll(p.Folder, private.FolderMode); err != nil {
		return err
	}
	if err := os.WriteFile(p.file(program.Label), text, readable); err != nil { //nolint:gosec // it has no secret
		return err
	}
	return p.start(ctx, program.Label)
}

func isFromGoRun(word string) bool { return strings.Contains(word, "/go-build") }

// settingsOf has the same bytes each time, because plutil sorts the names.
func (p Programs) settingsOf(ctx context.Context, program Program) ([]byte, error) {
	text, err := json.Marshal(settings{
		Label: program.Label, Command: program.Command, RunAtLoad: true, KeepAlive: true,
		Output: os.DevNull, Problems: filepath.Join(p.Logs, program.Log), Environment: program.Environment,
	})
	if err != nil {
		return nil, err
	}
	return plist.Text(ctx, text)
}

func (p Programs) start(ctx context.Context, label string) error {
	err := soon(ctx, func() (bool, error) {
		return p.launchctl(ctx, "bootstrap", domain(), p.file(label)) == nil, nil
	})
	if err != nil {
		return fmt.Errorf("macOS did not start %s: %w", label, err)
	}
	return nil
}

// Remove ends it for good. There may be none. The file stays until the program has ended: without it,
// nobody would know that there is one.
func (p Programs) Remove(ctx context.Context, label string) error {
	// This fails also if there is none, so what counts is whether it still runs afterwards.
	_ = p.launchctl(ctx, "bootout", domain()+"/"+label)
	err := soon(ctx, func() (bool, error) {
		isStarted, err := p.isStarted(ctx, label)
		return !isStarted, err
	})
	if err != nil {
		return fmt.Errorf("macOS did not end %s: %w", label, err)
	}
	err = os.Remove(p.file(label))
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	return err
}

// soon tries it again each second, because macOS needs a moment to let go of a program.
func soon(ctx context.Context, try func() (isDone bool, err error)) error {
	for range tries {
		if isDone, err := try(); err != nil || isDone {
			return err
		}
		select {
		case <-ctx.Done():
			return context.Cause(ctx)
		case <-time.After(time.Second):
		}
	}
	return fmt.Errorf("gave up after %d seconds", tries)
}

func (p Programs) file(label string) string { return filepath.Join(p.Folder, label+".plist") }

func (p Programs) launchctl(ctx context.Context, arguments ...string) error {
	return exec.CommandContext(ctx, p.Launchctl, arguments...).Run() //nolint:gosec // it is Apple's, or one of a test
}

// domain is your session on this Mac.
func domain() string { return fmt.Sprintf("gui/%d", os.Getuid()) }
