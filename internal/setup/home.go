package setup

import (
	"context"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
)

const (
	// PrepareHomeCommand is the part of this program that the setup starts as a project.
	PrepareHomeCommand = "prepare-home"

	// Sleipnr's own tools need no yes. The one that does asks for it every time, whatever is allowed.
	ownTools = "mcp__sleipnr__*"
	// Commits and pull requests carry only your name.
	onlyYourName = `{"commit": "", "pr": "", "sessionUrl": false}`
)

// PrepareHome brings a project what the agent needs. It has the rights of the project, so
// everything that it makes belongs to that account.
func PrepareHome(ctx context.Context, home string, out io.Writer) error {
	if home == "" {
		return errors.New("this account has no home")
	}
	syscall.Umask(0o077)
	return prepareHome(ctx, machine{run: (*exec.Cmd).Run, disk: home, out: out})
}

func prepareHome(ctx context.Context, home machine) error {
	for _, folder := range []string{".claude", ".config/sleipnr", "work"} {
		if err := home.makeFolder(folder); err != nil {
			return err
		}
	}
	if err := changeFile(home.on(".claude/settings.json"), chooseForAgent); err != nil {
		return err
	}
	// Lets Rex show what the agent is doing, and bring a conversation back after the server paused.
	if err := home.does(ctx, "env", "REX_AUTOSTART=0", "rex", "skill", "setup", "--agent", "claude"); err != nil {
		return err
	}
	return changeFile(home.on(".bashrc"), useOwnToken)
}

// changeFile leaves a file alone if nothing changes. Its contents are empty if it isn't there.
func changeFile(path string, change func(before []byte) ([]byte, error)) error {
	before, err := os.ReadFile(path)
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	after, err := change(before)
	if err != nil {
		return fmt.Errorf("%s: %w", filepath.Base(path), err)
	}
	if slices.Equal(before, after) {
		return nil
	}
	return os.WriteFile(path, after, onlyForOwner)
}

// agentSettings are the ones that Sleipnr chooses. All others stay as they are.
type agentSettings struct {
	NoConnectors jsontext.Value `json:"disableClaudeAiConnectors"`
	Permissions  permissions    `json:"permissions"`
	Attribution  jsontext.Value `json:"attribution,omitzero"`
	Others       jsontext.Value `json:",embed"`
}

type permissions struct {
	Allow  []string       `json:"allow"`
	Others jsontext.Value `json:",embed"`
}

func chooseForAgent(before []byte) ([]byte, error) {
	var settings agentSettings
	if len(before) > 0 {
		if err := json.Unmarshal(before, &settings); err != nil {
			return nil, err
		}
	}
	hasNoConnectors := string(settings.NoConnectors) == "true"
	allowsTools := slices.Contains(settings.Permissions.Allow, ownTools)
	if hasNoConnectors && allowsTools && settings.Attribution != nil {
		return before, nil
	}
	// Otherwise a login could load the Gmail, Drive and Notion connectors of the subscription.
	settings.NoConnectors = jsontext.Value("true")
	if !allowsTools {
		settings.Permissions.Allow = append(settings.Permissions.Allow, ownTools)
	}
	// A project can choose otherwise, and keeps that.
	if settings.Attribution == nil {
		settings.Attribution = jsontext.Value(onlyYourName)
	}
	after, err := json.Marshal(settings, jsontext.WithIndent("  "))
	return append(after, '\n'), err
}

func useOwnToken(before []byte) ([]byte, error) {
	if strings.Contains(string(before), "sleipnr/claude.env") {
		return before, nil
	}
	lines, err := files.ReadFile("files/home/bashrc")
	return slices.Concat(before, lines), err
}
