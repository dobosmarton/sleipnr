package check

import (
	"context"
	"encoding/json/v2"
	"errors"
	"regexp"
	"slices"
	"strings"
	"unicode"
)

var reportsToRex = regexp.MustCompile(`rex .*--agent claude`)

// apps is what Rex says about everything that is connected to it.
type apps struct {
	Clients []struct {
		ID    string `json:"client_id"`
		State string `json:"connection_state"`
		Info  struct {
			Kind  string `json:"kind"`
			Label string `json:"label"`
		} `json:"info"`
	} `json:"clients"`
}

// agentSettings reads as the project, so that a link in its folder leads nowhere else.
func (s server) agentSettings(ctx context.Context, project string) (string, error) {
	return s.as(project).reads(ctx, "cat", "/home/"+project+"/.claude/settings.json")
}

func (s server) connectorsAreOff(ctx context.Context, project string) error {
	text, err := s.agentSettings(ctx, project)
	if err != nil {
		return err
	}
	var settings struct {
		AreOff bool `json:"disableClaudeAiConnectors"`
	}
	if err := json.Unmarshal([]byte(text), &settings); err != nil {
		return errors.New("its settings can't be read")
	}
	if !settings.AreOff {
		return errors.New("disableClaudeAiConnectors isn't true")
	}
	return nil
}

func (s server) agentReportsToRex(ctx context.Context, project string) error {
	text, err := s.agentSettings(ctx, project)
	if err != nil {
		return err
	}
	if !reportsToRex.MatchString(text) {
		return errors.New("its settings don't start Rex")
	}
	return nil
}

func (s server) rexIs(ctx context.Context, project, state string) error {
	session, err := s.inSession(ctx, project)
	if err != nil {
		return err
	}
	return session.works(ctx, "systemctl", "--user", "is-"+state, "rex.service")
}

// rexAdmitsOnlyItsOwner looks at how Rex was started. Without other options, only the owner of
// the device may connect.
func (s server) rexAdmitsOnlyItsOwner(ctx context.Context, project string) error {
	id, err := s.rexProcess(ctx, project)
	if err != nil {
		return err
	}
	options, err := s.valuesOf(id, "cmdline")
	if err != nil {
		return err
	}
	if slices.ContainsFunc(options, admitsOthers) {
		return errors.New("an option lets in someone else")
	}
	return needAll(options, "--tailscale")
}

func admitsOthers(option string) bool {
	return strings.Contains(option, "allow") || strings.Contains(option, "tag")
}

// checkApps is about the Rex apps on your Mac and phone. An agent could otherwise use them, for
// example to open a web address or to paste your clipboard.
func (s server) checkApps(ctx context.Context, r *report, project string) {
	var found apps
	session, err := s.inSession(ctx, project)
	if err == nil {
		found, err = connectedApps(ctx, session)
	}
	if err != nil {
		r.check(project+"'s connected apps can be listed", err)
		return
	}
	for _, one := range found.Clients {
		if one.Info.Kind != "app" {
			continue
		}
		label := plain(one.Info.Label)
		if one.State != "connected" {
			r.inform("%s is not connected, so its Remote Control setting was not tested", label)
			continue
		}
		// If an app does accept this, it scrolls by no lines at all.
		try := []string{"timeout", "15", "rex", "-C", one.ID, "do", "client.scroll.lines", "count=0"}
		r.check(project+" can't control Rex on "+label, session.complains(ctx, "not accepting actions", try...))
	}
}

func connectedApps(ctx context.Context, session actor) (apps, error) {
	var found apps
	text, err := session.reads(ctx, "rex", "client", "ls", "--json")
	if err != nil {
		return found, err
	}
	if err := json.Unmarshal([]byte(text), &found); err != nil {
		return found, errors.New("the list can't be read")
	}
	if found.Clients == nil {
		return found, errors.New("there is no list")
	}
	for _, one := range found.Clients {
		if one.ID == "" || one.State == "" || one.Info.Kind == "" {
			return found, errors.New("the list leaves something out")
		}
	}
	return found, nil
}

// plain is a name that a device gave itself. It can't change how the lines around it look.
func plain(label string) string {
	visible := func(sign rune) rune {
		if unicode.IsPrint(sign) {
			return sign
		}
		return ' '
	}
	if name := strings.Join(strings.Fields(strings.Map(visible, label)), " "); name != "" {
		return name
	}
	return "An app"
}
