package tailscale

import (
	"fmt"
	"net/http"
	"slices"
	"strings"
	"testing"
)

const (
	serverJoins  = `{"do": "expect server", "device": "dev1"}`
	projectJoins = `{"do": "expect project", "device": "dev1-p1"}`
	letIn        = `{"do": "approve newcomer"}`
)

func listed(id, name, tags, owner string) string {
	return fmt.Sprintf(`{"nodeId": %q, "name": "%s.example.ts.net", "user": %q, "authorized": false, "tags": %s, "created": "2027-01-02T09:05:00Z"}`,
		id, name, owner, tags)
}

const you = "you@example.com"

func TestOnlyTheExpectedDeviceIsApproved(t *testing.T) {
	for name, one := range map[string]struct{ expect, device, problem string }{
		"server":                      {serverJoins, listed("new", "dev1", `["tag:server"]`, ""), ""},
		"project":                     {projectJoins, listed("new", "dev1-p1", `[]`, you), ""},
		"server without a tag":        {serverJoins, listed("new", "dev1", `[]`, you), "Nothing was approved"},
		"server with another tag":     {serverJoins, listed("new", "dev1", `["tag:server", "tag:other"]`, ""), "Nothing was approved"},
		"server with another name":    {serverJoins, listed("new", "dev1-1", `["tag:server"]`, ""), "Nothing was approved"},
		"project with a tag":          {projectJoins, listed("new", "dev1-p1", `["tag:server"]`, you), "Nothing was approved"},
		"project of someone else":     {projectJoins, listed("new", "dev1-p1", `[]`, "someone@example.com"), "Nothing was approved"},
		"another project":             {projectJoins, listed("new", "dev1-p2", `[]`, you), "Nothing was approved"},
		"the right one and a strange": {serverJoins, listed("new", "dev1", `["tag:server"]`, "") + "," + listed("x", "other", `[]`, you), "Nothing was approved"},
		"two with the right name":     {serverJoins, listed("new", "dev1", `["tag:server"]`, "") + "," + listed("x", "dev1", `["tag:server"]`, ""), "two devices"},
	} {
		w := newWorld(t).startWizard()
		w.expect(one.expect, "[]")
		w.expect(letIn, "false")
		w.devices = "[" + one.device + "]"
		if one.problem == "" {
			w.expect(letIn, "true")
			if writes := w.writes(); !slices.Equal(writes, []string{"POST device/new/authorized"}) {
				t.Errorf("%s: it did %q", name, writes)
			}
		} else if got := w.ask(letIn); !strings.Contains(got, one.problem) || len(w.writes()) > 0 {
			t.Errorf("%s: got %s after %q", name, got, w.writes())
		}
		w.leave()
	}
}

func TestOneFromBeforeNeedsYourYes(t *testing.T) {
	w := newWorld(t).startWizard()
	w.devices = "[" + listed("old", "dev1-p1", `[]`, you) + "," + listed("wrong", "dev1-p1", `["tag:server"]`, you) + "]"
	w.expect(projectJoins, `[{"id":"old","name":"dev1-p1","since":"2 January, 09:05 UTC"}]`)
	w.expect(letIn, "false")
	w.expectProblem(`{"do": "approve earlier", "id": "wrong"}`, "not approved")
	if writes := w.writes(); len(writes) > 0 {
		t.Errorf("it did %q", writes)
	}
	w.expect(`{"do": "approve earlier", "id": "old"}`, "null")
	if writes := w.writes(); !slices.Equal(writes, []string{"POST device/old/authorized"}) {
		t.Errorf("it did %q", writes)
	}
	w.leave()
}

func TestWithoutKnowingWhoWasThereNobodyIsApproved(t *testing.T) {
	w := newWorld(t).startWizard()
	w.expectProblem(letIn, "no device is expected")
	w.expectProblem(`{"do": "approve earlier", "id": "old"}`, "no device is expected")
	for _, devices := range []string{"null", `[{"name": "dev1"}]`} {
		w.devices = devices
		w.expectProblem(serverJoins, "unreadable")
		w.expectProblem(letIn, "no device is expected")
	}
	w.leave()
}

func TestOnlyTheNamedDevicesAreRemoved(t *testing.T) {
	w := newWorld(t).startWizard()
	w.devices = "[" + listed("1", "dev1", `[]`, "") + "," + listed("2", "dev10", `[]`, "") + "," + listed("3", "phone", `[]`, you) + "]"
	w.expect(`{"do": "find devices", "names": ["dev1", "dev1-p1"]}`, `["dev1"]`)
	w.expect(`{"do": "remove devices", "names": ["dev1", "dev1-p1"]}`, "null")
	if writes := w.writes(); !slices.Equal(writes, []string{"DELETE device/1"}) {
		t.Errorf("it did %q", writes)
	}
	w.leave()
}

func TestAMissingRightIsToldApartFromOtherProblems(t *testing.T) {
	w := newWorld(t).startWizard()
	w.rights = "devices:core:read"
	w.devices = "[" + listed("1", "dev1", `[]`, "") + "]"
	remove := `{"do": "remove devices", "names": ["dev1"]}`
	if got := w.ask(remove); !strings.Contains(got, `"lacks_right":true`) || len(w.writes()) > 0 {
		t.Errorf("got %s after %q", got, w.writes())
	}
	w.refuses["GET devices"] = http.StatusForbidden
	if got := w.ask(remove); !strings.Contains(got, `"lacks_right":true`) {
		t.Errorf("got %s", got)
	}
	w.refuses["GET devices"] = http.StatusInternalServerError
	if got := w.ask(remove); !strings.Contains(got, `"lacks_right":false`) {
		t.Errorf("got %s", got)
	}
	w.leave()
}

func TestWhatTheWizardMayNotSay(t *testing.T) {
	w := newWorld(t).startWizard()
	for _, line := range []string{"", "secret", `{"do": "lend", "tokn": "secret"}`, `{"do": "fly"}`} {
		got := w.ask(line)
		if !strings.Contains(got, "doesn't know") || strings.Contains(got, "secret") {
			t.Errorf("%q: got %s", line, got)
		}
	}
	w.leave()
}
