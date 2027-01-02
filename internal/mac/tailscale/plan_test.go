package tailscale

import (
	"net/http"
	"slices"
	"strings"
	"testing"
)

func TestAPlanShowsBothChangesAndWritesNothing(t *testing.T) {
	w := newWorld(t)
	var says strings.Builder
	w.noError(w.tailnet.Plan(t.Context(), &says))
	for _, change := range []string{"\n- ", `"*"`, `+     "p1": "100.64.1.1",`, "- " + `  "devicesApprovalOn": false`} {
		if !strings.Contains("\n"+says.String(), change) {
			t.Errorf("%q is missing in\n%s", change, says.String())
		}
	}
	if writes := w.writes(); len(writes) > 0 {
		t.Errorf("it did %q", writes)
	}
}

func TestApplyTurnsOnApprovalBeforeItWritesTheRules(t *testing.T) {
	w := newWorld(t)
	var says strings.Builder
	w.noError(w.tailnet.Apply(t.Context(), &says))
	if writes := w.writes(); !slices.Equal(writes, []string{"PATCH settings", "POST acl"}) {
		t.Errorf("it did %q", writes)
	}
	if !strings.HasSuffix(says.String(), "\nApplied. Tailscale matches the code.\n") {
		t.Errorf("got %s", says.String())
	}
	says.Reset()
	w.noError(w.tailnet.Apply(t.Context(), &says))
	if says.String() != "Tailscale already matches the code.\n" || len(w.writes()) != 2 {
		t.Errorf("got %s after %q", says.String(), w.writes())
	}
}

func TestNothingIsWrittenIfItIsNotSafe(t *testing.T) {
	for reason, set := range map[string]func(*world){
		"test(s) failed": func(w *world) { w.rejection = `{"message":"test(s) failed"}` },
		"no version":     func(w *world) { w.version = "" },
		"lacks a right":  func(w *world) { w.refuses["GET acl"] = http.StatusForbidden },
		"unreadable":     func(w *world) { w.policy = "not JSON" },
		"(302)":          func(w *world) { w.refuses["GET acl"] = http.StatusFound },
	} {
		w := newWorld(t)
		set(w)
		var says strings.Builder
		if err := w.tailnet.Apply(t.Context(), &says); err == nil || !strings.Contains(err.Error(), reason) {
			t.Errorf("%s: got %v", reason, err)
		}
		if writes := w.writes(); len(writes) > 0 {
			t.Errorf("%s: it did %q", reason, writes)
		}
	}
}

func TestRulesThatSomebodyElseChangedAreKept(t *testing.T) {
	w := newWorld(t)
	w.changes = true
	var says strings.Builder
	err := w.tailnet.Apply(t.Context(), &says)
	if err == nil || !strings.Contains(err.Error(), "changed since") || w.policy != openToAll {
		t.Errorf("got %v, and the rules are %s", err, w.policy)
	}
}

func TestAWriteThatDidNotStickIsAProblem(t *testing.T) {
	w := newWorld(t)
	w.ignoresRules = true
	var says strings.Builder
	if err := w.tailnet.Apply(t.Context(), &says); err == nil || !strings.Contains(err.Error(), "still differs") {
		t.Errorf("got %v", err)
	}
}

func TestTheWizardAppliesExactlyWhatYouSaw(t *testing.T) {
	w := newWorld(t).startWizard()
	w.expectProblem(`{"do": "apply"}`, "no plan was shown")
	if shown := w.ask(`{"do": "plan"}`); !strings.Contains(shown, "100.64.1.1") {
		t.Errorf("got %s", shown)
	}
	w.write("dev1.tailnet.json", strings.Replace(w.read("dev1.tailnet.json"), "100.64.1.1", "100.64.1.99", 1))
	w.expect(`{"do": "apply"}`, "null")
	if strings.Contains(w.policy, "100.64.1.99") || !strings.Contains(w.policy, "100.64.1.1") {
		t.Errorf("the rules are %s", w.policy)
	}
	w.expectProblem(`{"do": "apply"}`, "no plan was shown")
	// This one is for what you agreed to already.
	w.expect(`{"do": "update"}`, "null")
	if !strings.Contains(w.policy, "100.64.1.99") {
		t.Errorf("the rules are %s", w.policy)
	}
	w.leave()
}

func TestAfterARefusedPlanNothingCanBeApplied(t *testing.T) {
	w := newWorld(t).startWizard()
	w.ask(`{"do": "plan"}`)
	w.rejection = `{"message":"test(s) failed"}`
	w.expectProblem(`{"do": "plan"}`, "test(s) failed")
	w.expectProblem(`{"do": "apply"}`, "no plan was shown")
	w.leave()
}

func TestAProjectIsTrustedInTheRulesAndThenInTheConfig(t *testing.T) {
	w := newWorld(t).startWizard()
	before := w.read("dev1.tailnet.json")
	w.changes = true
	w.expectProblem(`{"do": "trust", "projects": ["p1"]}`, "changed since")
	if w.read("dev1.tailnet.json") != before {
		t.Error("the config has a rule that Tailscale refused")
	}
	w.changes = false
	w.expect(`{"do": "trust", "projects": ["p1"]}`, "null")
	config, err := w.tailnet.files.Tailnet()
	if err != nil || !slices.Equal(config.TestedFileAccounts, []string{"p1"}) || !strings.Contains(w.policy, `"action":"accept"`) {
		t.Errorf("got %v, %v and %s", config, err, w.policy)
	}
	asked := len(w.log)
	w.expect(`{"do": "trust", "projects": ["p1"]}`, "null")
	if len(w.log) != asked {
		t.Error("it asked Tailscale for a change that is there already")
	}
	w.expect(`{"do": "trust", "projects": []}`, "null")
	if strings.Contains(w.policy, `"action":"accept"`) {
		t.Errorf("the rules are %s", w.policy)
	}
	w.leave()
}

func TestAfterClosingNothingReachesAnything(t *testing.T) {
	w := newWorld(t).startWizard()
	w.expect(`{"do": "close"}`, "null")
	if want := `{"hosts":{},"tagOwners":{"tag:server":["you@example.com"]},"grants":[],"ssh":[],"tests":[],"sshTests":[]}`; w.policy != want {
		t.Errorf("got %s", w.policy)
	}
	w.leave()
}

func TestNamesNeedMagicDNSAndHTTPS(t *testing.T) {
	w := newWorld(t).startWizard()
	for _, one := range []struct{ names, https, areOn bool }{{true, false, false}, {false, true, false}, {true, true, true}} {
		w.names, w.https = one.names, one.https
		w.expect(`{"do": "names are on"}`, map[bool]string{true: "true", false: "false"}[one.areOn])
	}
	w.names, w.https = false, false
	w.expect(`{"do": "turn on names"}`, "null")
	if !w.names || !w.https || w.needsApprove {
		t.Errorf("names %v, https %v, approval %v", w.names, w.https, w.needsApprove)
	}
	w.leave()
}
