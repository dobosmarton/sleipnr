package gate

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"syscall"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

const (
	// The longest text that GitHub takes is 64K signs, and in JSON each can need 12 bytes.
	maxRequestBytes = 1024 * 1024

	// SettingsVariable tells the hook where the settings are.
	SettingsVariable = "SLEIPNR_GATE_SETTINGS"
	// RepositoryVariable tells the hook which repository the push is for.
	RepositoryVariable = "SLEIPNR_GATE_REPOSITORY"
	// CheckPushCommand is what the hook runs.
	CheckPushCommand = "check-push"
)

// What Git does for a project, and Git's own name for it.
var services = map[protocol.Wish]string{"git-upload-pack": "upload-pack", "git-receive-pack": "receive-pack"}

// Second locks: the rules refuse the same, and say why.
var locks = []string{
	"-c", "receive.denyDeletes=true",
	"-c", "receive.denyNonFastForwards=true",
	"-c", "receive.fsckObjects=true",
	"-c", "receive.maxInputSize=1g",
}

// Gate answers one connection from a project.
type Gate struct {
	// Program is the full path of this program, because Git's hook runs it again. It can't find
	// out by itself: on the server, it doesn't see /proc.
	Program      string
	SettingsPath string
}

// Answer reads what the project wants, and does it. The project can fetch and push, or ask for
// one of the wishes, for one of its own repositories. After a yes to fetching or pushing, Git
// takes over this program, so then Answer never returns.
func (g Gate) Answer(ctx context.Context, requests io.Reader, answers io.Writer) error {
	s, err := readSettings(g.SettingsPath)
	if err != nil {
		return err
	}
	line, err := readLine(requests)
	if err != nil {
		return err
	}
	request, err := detailsIn[protocol.Request](line)
	if err != nil {
		return err
	}
	if err := s.refuseOthers(request.Repository); err != nil {
		return err
	}
	if service, isGit := services[request.Do]; isGit {
		return g.becomeGit(ctx, service, s, request.Repository)
	}
	result, err := carryOut(ctx, request, line, s)
	if err != nil {
		return err
	}
	text, err := protocol.EncodeLine(result)
	if err != nil {
		return err
	}
	_, err = answers.Write(text)
	return err
}

// readLine takes one byte at a time, because what follows the first line is for Git.
func readLine(requests io.Reader) ([]byte, error) {
	var line bytes.Buffer
	one := make([]byte, 1)
	for line.Len() < maxRequestBytes {
		if _, err := io.ReadFull(requests, one); err != nil {
			return nil, fmt.Errorf("the request broke off: %w", err)
		}
		if one[0] == '\n' {
			return line.Bytes(), nil
		}
		line.WriteByte(one[0])
	}
	return nil, errors.New("the request is too long")
}

// becomeGit only returns if something is wrong. From then on, Git itself talks to the
// project's Git. For a push, it runs the hook before it accepts anything.
func (g Gate) becomeGit(ctx context.Context, service string, s *settings, repository string) error {
	copyOf, err := openMirror(s, repository)
	if err != nil {
		return err
	}
	if err := copyOf.refresh(ctx); err != nil {
		return err
	}
	hooks, err := g.writeHook(filepath.Join(s.State, "hooks"))
	if err != nil {
		return err
	}
	git, err := exec.LookPath("git")
	if err != nil {
		return err
	}
	command := slices.Concat([]string{"git"}, always, locks,
		[]string{"-c", "core.hooksPath=" + hooks, service, copyOf.folder})
	forTheHook := []string{SettingsVariable + "=" + g.SettingsPath, RepositoryVariable + "=" + repository}
	return syscall.Exec(git, command, environmentWith(alone, forTheHook)) //nolint:gosec // our own words
}

// writeHook puts it into the folder in one step. Git takes the name of the file as the moment
// to run it, and would go on without a word if it weren't there or couldn't be started.
func (g Gate) writeHook(folder string) (string, error) {
	if !filepath.IsAbs(g.Program) {
		return "", fmt.Errorf("the gatekeeper has to be started with its full path, not as %s", g.Program)
	}
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return "", err
	}
	draft := filepath.Join(folder, fmt.Sprintf("draft-%d", os.Getpid()))
	quoted := "'" + strings.ReplaceAll(g.Program, "'", `'\''`) + "'"
	hook := fmt.Sprintf("#!/bin/sh\nexec %s %s\n", quoted, CheckPushCommand)
	if err := os.WriteFile(draft, []byte(hook), 0o700); err != nil { //nolint:gosec // Git has to start it
		return "", err
	}
	return folder, os.Rename(draft, filepath.Join(folder, "pre-receive"))
}
