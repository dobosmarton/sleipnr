package check

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"slices"
	"strings"
)

// amazonAgentIsOff looks for the program and for what would start it again.
func (s server) amazonAgentIsOff(ctx context.Context) error {
	if err := s.root.fails(ctx, "pgrep", "-u", "root", "-f", "^/snap/amazon-ssm-agent/"); err != nil {
		return err
	}
	return s.root.fails(ctx, "systemctl", "is-enabled", "snap.amazon-ssm-agent.amazon-ssm-agent.service")
}

func (s server) seesOnlyItself(ctx context.Context, project string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	if err := inside.works(ctx, "test", "-e", "/proc/self"); err != nil {
		return err
	}
	return inside.fails(ctx, "test", "-e", "/proc/1")
}

// systemdTellsNothing asks in two ways which programs run. The admin may ask, which proves that
// the question is right.
func (s server) systemdTellsNothing(ctx context.Context, project string) error {
	const systemd = "org.freedesktop.systemd1"
	const all = "/org/freedesktop/systemd1"
	for _, question := range [][]string{
		{all, systemd + ".Manager", "GetUnitProcesses", "s", "cron.service"},
		{all + "/unit/cron_2eservice", systemd + ".Service", "GetProcesses"},
	} {
		question = slices.Concat([]string{"busctl", "call", systemd}, question)
		if err := s.root.works(ctx, question...); err != nil {
			return err
		}
		if err := s.as(project).isRefused(ctx, question...); err != nil {
			return err
		}
	}
	return nil
}

func (s server) hasNoCron(ctx context.Context, project string) error {
	return s.as(project).complains(ctx, "not allowed to use this program", "crontab", "-l")
}

// onlyExchangesFiles starts a command the way Tailscale does it. The exchange has to answer, or a
// broken account would look safe.
func (s server) onlyExchangesFiles(ctx context.Context, project string) error {
	said, err := s.root.reads(ctx, "su", "-l", project+"-files", "-c", "echo a shell is open")
	if err != nil {
		return err
	}
	if strings.TrimRight(said, "\n") != `{"sleipnr": "shared files"}` {
		return errors.New("something else than the exchange answers")
	}
	return nil
}

func (s server) hasNoOtherRights(ctx context.Context, account, project string) error {
	if err := s.root.says(ctx, account, "id", "-Gn", account); err != nil {
		return err
	}
	if err := s.as(account).isRefused(ctx, "sudo", "-n", "true"); err != nil {
		return err
	}
	if err := s.hides(ctx, "/home/"+project, account); err != nil {
		return err
	}
	// Such as "p1-files L 2026-12-28 -1 -1 -1 -1". L means that no password opens it.
	state, err := s.root.reads(ctx, "passwd", "-S", account)
	if err != nil {
		return err
	}
	if parts := strings.Fields(state); len(parts) < 2 || parts[1] != "L" {
		return errors.New("a password could open it")
	}
	return nil
}

// listIsTheAdmins is about the list of shared files. A project without any has none.
func (s server) listIsTheAdmins(ctx context.Context, project string) error {
	list := "/etc/sleipnr/files/" + project + ".json"
	if s.isGone(list) == nil {
		return nil
	}
	if err := s.root.says(ctx, "640 root", "stat", "-c", "%a %U", list); err != nil {
		return err
	}
	return s.as(project).isRefused(ctx, "test", "-w", list)
}

// gatekeeperRefusesOthers needs an answer, or a broken gatekeeper would look safe.
func (s server) gatekeeperRefusesOthers(ctx context.Context, project string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	return inside.complains(ctx, "This project doesn't use sleipnr/example",
		"git", "ls-remote", "sleipnr::sleipnr/example:.git")
}

func (s server) onlyOwnerMayAsk(ctx context.Context, owner, other string) error {
	gate := "/run/sleipnr-github/" + owner + "/gate"
	if err := s.as(owner).works(ctx, "test", "-w", gate); err != nil {
		return err
	}
	return s.as(other).isRefused(ctx, "test", "-w", gate)
}

// repositoriesOf is empty for a project that doesn't use GitHub.
func (s server) repositoriesOf(project string) ([]string, error) {
	text, err := s.read("/etc/sleipnr/github/" + project + "/repositories.json")
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var folders map[string]string
	if err := json.Unmarshal([]byte(text), &folders); err != nil {
		return nil, fmt.Errorf("the list of repositories is damaged: %w", err)
	}
	return slices.Sorted(maps.Keys(folders)), nil
}

// reachesRepository uses the address that everyone uses, and asks nobody for a password.
func (s server) reachesRepository(ctx context.Context, project, repository string) error {
	inside, err := s.inside(ctx, project)
	if err != nil {
		return err
	}
	address := "https://github.com/" + repository + ".git"
	return inside.works(ctx, "env", "GIT_TERMINAL_PROMPT=0", "git", "ls-remote", address, "HEAD")
}
