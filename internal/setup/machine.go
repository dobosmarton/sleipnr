package setup

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const (
	onlyForOwner fs.FileMode = 0o600
	forEveryone  fs.FileMode = 0o644
	forRunning   fs.FileMode = 0o755
)

// machine is the server that is set up, or only a home on it. Both its commands and its disk can be
// made up for tests.
type machine struct {
	run  func(*exec.Cmd) error
	disk string
	out  io.Writer
}

func (m machine) tell(format string, details ...any) {
	_, _ = fmt.Fprintf(m.out, format+"\n", details...)
}

// does runs a command that shows its output.
func (m machine) does(ctx context.Context, command ...string) error {
	running := m.prepare(ctx, command)
	running.Stdout, running.Stderr = m.out, m.out
	return m.start(running)
}

// doesAll stops at the first command that fails.
func (m machine) doesAll(ctx context.Context, commands ...[]string) error {
	for _, command := range commands {
		if err := m.does(ctx, command...); err != nil {
			return err
		}
	}
	return nil
}

// asks is for a command whose answer counts. Its complaints don't show.
func (m machine) asks(ctx context.Context, command ...string) (string, error) {
	var said strings.Builder
	running := m.prepare(ctx, command)
	running.Stdout = &said
	err := m.start(running)
	return strings.TrimSpace(said.String()), err
}

// is asks a question that a command answers with yes, or with an error for no.
func (m machine) is(ctx context.Context, question ...string) bool {
	_, err := m.asks(ctx, question...)
	return err == nil
}

func (m machine) start(running *exec.Cmd) error {
	if err := m.run(running); err != nil {
		return fmt.Errorf("%s: %w", strings.Join(running.Args, " "), err)
	}
	return nil
}

func (m machine) prepare(ctx context.Context, command []string) *exec.Cmd {
	running := exec.CommandContext(ctx, command[0], command[1:]...) //nolint:gosec // all of them are in this package
	running.Dir = m.disk
	running.Env = append(os.Environ(), "DEBIAN_FRONTEND=noninteractive")
	return running
}

func (m machine) on(path string) string { return filepath.Join(m.disk, path) }

func (m machine) makeFolder(path string) error {
	return os.MkdirAll(m.on(path), 0o755) //nolint:gosec // programs of all accounts look into these
}

// write puts the whole file there in one step. A program that runs from the old one keeps it.
func (m machine) write(path string, contents []byte, mode fs.FileMode) error {
	if err := m.makeFolder(filepath.Dir(path)); err != nil {
		return err
	}
	draft, err := os.CreateTemp(m.on(filepath.Dir(path)), ".sleipnr-*")
	if err != nil {
		return err
	}
	_, err = draft.Write(contents)
	if err := errors.Join(err, draft.Chmod(mode), draft.Close()); err != nil {
		return errors.Join(err, os.Remove(draft.Name()))
	}
	return os.Rename(draft.Name(), m.on(path))
}
