package check

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"slices"
	"strings"
	"syscall"
	"time"
)

const (
	// A command that hangs is a test that can't run.
	mostTime = time.Minute
	// For a command that is asked to stop, and for programs that it leaves behind.
	timeToEnd = 5 * time.Second
	// A project can make its files and programs say anything, without an end.
	mostBytes = 1 << 20

	// Not an ending of its own. Nobody knows what the command would have said.
	couldNotRun = -1
	// What timeout, env and shells answer if they fail themselves, or can't start the command.
	brokenBefore      = 125
	notAllowedToStart = 126
	notFound          = 127
)

// answer is what a command said, and how it ended.
type answer struct {
	said       string
	complained string
	code       int
}

func (a answer) ran() bool {
	return !slices.Contains([]int{couldNotRun, brokenBefore, notAllowedToStart, notFound}, a.code)
}

// runner runs a command and waits for its end. Several can run at the same time.
type runner func(ctx context.Context, command []string) answer

// actor runs commands in one way: as root, as a project, or where a project's programs run.
type actor struct {
	run    runner
	before []string
}

func (a actor) with(more ...string) actor { return actor{a.run, slices.Concat(a.before, more)} }

func (a actor) asks(ctx context.Context, command ...string) answer {
	return a.run(ctx, slices.Concat(a.before, command))
}

// works has an error unless the command ran and worked.
func (a actor) works(ctx context.Context, command ...string) error {
	if got := a.asks(ctx, command...); got.code != 0 {
		return a.problem(command, got)
	}
	return nil
}

// fails has an error unless the command ran and failed.
func (a actor) fails(ctx context.Context, command ...string) error {
	if got := a.asks(ctx, command...); got.code == 0 || !got.ran() {
		return a.problem(command, got)
	}
	return nil
}

// isRefused also asks for something harmless first. Otherwise an account that is missing would
// look like one that has no rights.
func (a actor) isRefused(ctx context.Context, command ...string) error {
	if err := a.works(ctx, "true"); err != nil {
		return err
	}
	return a.fails(ctx, command...)
}

// says compares only the words, because some commands fail while they say what we want to hear.
func (a actor) says(ctx context.Context, expected string, command ...string) error {
	got := a.asks(ctx, command...)
	if !got.ran() {
		return a.problem(command, got)
	}
	if strings.TrimRight(got.said, "\n") != expected {
		return fmt.Errorf("%s doesn't say %q", a.describe(command), expected)
	}
	return nil
}

// complains is for a refusal that has to come with its reason.
func (a actor) complains(ctx context.Context, reason string, command ...string) error {
	got := a.asks(ctx, command...)
	if !got.ran() {
		return a.problem(command, got)
	}
	if !strings.Contains(got.said+got.complained, reason) {
		return fmt.Errorf("%s doesn't say %q", a.describe(command), reason)
	}
	return nil
}

// reads is what the command says, if it works.
func (a actor) reads(ctx context.Context, command ...string) (string, error) {
	got := a.asks(ctx, command...)
	if got.code != 0 {
		return "", a.problem(command, got)
	}
	return got.said, nil
}

// problem never repeats what the command said. A project could have written that.
func (a actor) problem(command []string, got answer) error {
	switch {
	case !got.ran():
		return fmt.Errorf("%s can't run", a.describe(command))
	case got.code == 0:
		return fmt.Errorf("%s works", a.describe(command))
	default:
		return fmt.Errorf("%s ends with %d", a.describe(command), got.code)
	}
}

func (a actor) describe(command []string) string {
	return strings.Join(slices.Concat(a.before, command), " ")
}

func runCommand(ctx context.Context, command []string) answer {
	ctx, cancel := context.WithTimeout(ctx, mostTime)
	defer cancel()
	var said, complained limited
	running := prepare(ctx, command)
	running.Stdout, running.Stderr = &said, &complained
	code := codeOf(running.Run())
	// One that was stopped may still end like one that was refused.
	if ctx.Err() != nil || said.isTooMuch || complained.isTooMuch {
		code = couldNotRun
	}
	return answer{said.String(), complained.String(), code}
}

func codeOf(err error) int {
	if err == nil {
		return 0
	}
	if ended, isEnd := errors.AsType[*exec.ExitError](err); isEnd {
		return ended.ExitCode() // couldNotRun if something killed it
	}
	return couldNotRun
}

func prepare(ctx context.Context, command []string) *exec.Cmd {
	running := exec.CommandContext(ctx, command[0], command[1:]...) //nolint:gosec // all of them are in this package
	// Their words are compared here, so they speak English.
	running.Env = append(os.Environ(), "LC_ALL=C.UTF-8")
	// sudo passes this on to what it started. It can't pass on a kill.
	running.Cancel = func() error { return running.Process.Signal(syscall.SIGTERM) }
	running.WaitDelay = timeToEnd
	return running
}

// limited stops a command that says too much.
type limited struct {
	strings.Builder

	isTooMuch bool
}

func (l *limited) Write(more []byte) (int, error) {
	if l.Len()+len(more) > mostBytes {
		l.isTooMuch = true
		return 0, io.ErrShortBuffer
	}
	return l.Builder.Write(more)
}
