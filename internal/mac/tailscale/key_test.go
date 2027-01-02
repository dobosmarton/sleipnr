package tailscale

import (
	"encoding/hex"
	"io"
	"net/http"
	"os"
	"slices"
	"strings"
	"testing"
	"time"
)

func TestMacOSAsksForTheKeyOnlyOnce(t *testing.T) {
	w := newWorld(t).startWizard()
	w.expect(`{"do": "has key"}`, "true")
	if strings.Contains(w.read("words"), "-w") {
		t.Error("it opened the key only to see whether it is there")
	}
	w.expect(`{"do": "look at key"}`, `{"state":"works","lacks":[]}`)
	w.ask(`{"do": "plan"}`)
	w.expect(`{"do": "apply"}`, "null")
	if opened := strings.Count(w.read("words"), "-w"); opened != 1 || w.tokens != 1 {
		t.Errorf("the key was opened %d times for %d tokens", opened, w.tokens)
	}
	w.tailnet.ends = time.Now()
	w.ask(`{"do": "plan"}`)
	if w.tokens != 2 {
		t.Error("it uses a token that has ended")
	}
	w.leave()
}

func TestTheStatesOfAKey(t *testing.T) {
	for state, set := range map[string]func(*world){
		`{"state":"missing","lacks":[]}`: func(w *world) { w.noError(os.Remove(w.path("account"))) },
		`{"state":"refused","lacks":[]}`: func(w *world) { w.refuses["token"] = http.StatusUnauthorized },
		`{"state":"works","lacks":["feature_settings","networking_settings","dns","devices:core"]}`: func(w *world) {
			w.rights = "policy_file devices:core:read"
		},
	} {
		w := newWorld(t).startWizard()
		set(w.world)
		w.expect(`{"do": "look at key"}`, state)
		w.leave()
	}
}

// Setup would make another key, and removing a server would leave this one behind.
func TestAKeychainThatDoesNotOpenIsNotAMissingKey(t *testing.T) {
	w := newWorld(t).startWizard()
	w.write("refuses", "")
	w.expectProblem(`{"do": "look at key"}`, "did not open")
	w.write("locked", "")
	w.expectProblem(`{"do": "look at key"}`, "did not say")
	w.expectProblem(`{"do": "has key"}`, "did not say")
	w.leave()
}

func TestAnUnreadableAnswerNeverShowsTheToken(t *testing.T) {
	w := newWorld(t).startWizard()
	w.rights = `", "broken`
	if got := w.ask(`{"do": "plan"}`); !strings.Contains(got, "unreadable") || strings.Contains(got, "test-token") {
		t.Errorf("got %s", got)
	}
	w.leave()
}

// --- Making one ---

const lendIt = `{"do": "lend", "token": "` + lentToken + `"}`

func TestALimitedKeyIsMadeAndTheAccessTokenIsGivenBack(t *testing.T) {
	w := newWorld(t).startWizard()
	w.policy = withTag
	w.expect(`{"do": "look at key"}`, `{"state":"works","lacks":[]}`)
	said := []string{
		w.ask(lendIt), w.ask(`{"do": "has tag"}`), w.ask(`{"do": "make key"}`), w.ask(`{"do": "give back"}`),
	}
	if want := []string{
		`{"answer":null,"lacks_right":false}`, `{"answer":true,"lacks_right":false}`,
		`{"answer":{"description":"Sleipnr wizard for dev1","older":"none"},"lacks_right":false}`,
		`{"answer":true,"lacks_right":false}`,
	}; !slices.Equal(said, want) {
		t.Errorf("got %q", said)
	}
	if log := w.log; !slices.Equal(log[len(log)-3:], []string{"POST keys", "GET keys", "DELETE keys/kLENT"}) {
		t.Errorf("it did %q", log)
	}
	if got := w.read("account") + " " + w.read("secret"); got != "kNEW "+hex.EncodeToString([]byte(newSecret)) {
		t.Errorf("the Keychain has %s", got)
	}
	if guard := w.read("guard"); guard != `-T ""` {
		t.Errorf("any program could read the key: %q", guard)
	}
	// It doesn't go on with the token of the older key.
	w.expect(`{"do": "look at key"}`, `{"state":"works","lacks":[]}`)
	if w.tokens != 2 {
		t.Errorf("it bought %d tokens", w.tokens)
	}
	if problems := w.leave(); problems != "" {
		t.Errorf("got %q", problems)
	}
	for _, secret := range []string{lentToken, newSecret} {
		if strings.Contains(w.read("words")+strings.Join(said, ""), secret) {
			t.Error("a secret could be seen")
		}
	}
}

func TestTheKeyCanOnlyDoWhatItNeeds(t *testing.T) {
	w := newWorld(t).startWizard()
	w.ask(lendIt)
	w.ask(`{"do": "make key"}`)
	scopes := slices.Concat(strings.Fields(allRights), []string{"devices:posture_attributes"})
	wanted := map[string][]string{"scopes": scopes, "tags": {"tag:server"}, "keyType": {"client"}}
	for name, values := range wanted {
		got, isList := w.askedFor[name].([]any)
		if !isList {
			got = []any{w.askedFor[name]}
		}
		if !slices.EqualFunc(got, values, func(one any, other string) bool { return one == other }) {
			t.Errorf("%s: got %v", name, got)
		}
	}
	w.leave()
}

func TestAMissingTagIsAddedAndTheRulesStay(t *testing.T) {
	for before, after := range map[string]string{
		`{"grants":["mine"],"tagOwners":{"tag:other":[]}}`: `{"grants":["mine"],"tagOwners":{"tag:other":[],"tag:server":["you@example.com"]}}`,
		`{"grants":["mine"]}`:                              `{"grants":["mine"],"tagOwners":{"tag:server":["you@example.com"]}}`,
	} {
		w := newWorld(t).startWizard()
		w.policy = before
		w.ask(lendIt)
		w.expect(`{"do": "has tag"}`, "false")
		w.expect(`{"do": "add tag"}`, "null")
		if w.policy != after {
			t.Errorf("got %s", w.policy)
		}
		w.leave()
	}
}

func TestATagIsOnlyAddedToRulesThatAreThere(t *testing.T) {
	for _, set := range []func(*world){
		func(w *world) { w.version = "" },
		func(w *world) { w.policy = "null" },
	} {
		w := newWorld(t).startWizard()
		set(w.world)
		w.ask(lendIt)
		w.expectProblem(`{"do": "add tag"}`, "nothing was changed")
		w.leave()
	}
}

func TestSomebodyWithoutTheRoleIsToldApart(t *testing.T) {
	w := newWorld(t).startWizard()
	w.refuses["POST keys"] = http.StatusForbidden
	w.ask(lendIt)
	if got := w.ask(`{"do": "make key"}`); !strings.Contains(got, `"lacks_right":true`) {
		t.Errorf("got %s", got)
	}
	w.leave()
}

func TestOnlyOlderKeysForThisServerAreDeleted(t *testing.T) {
	w := newWorld(t).startWizard()
	w.keys = `[{"id": "kNEW", "keyType": "client", "description": "Sleipnr wizard for dev1"},
		{"id": "kOLD", "keyType": "client", "description": "Sleipnr wizard for dev1"},
		{"id": "kDEV2", "keyType": "client", "description": "Sleipnr wizard for dev2"},
		{"id": "kAUTH", "keyType": "auth", "description": "Sleipnr wizard for dev1"},
		{"id": "kLENT", "keyType": "api"}]`
	w.ask(lendIt)
	w.expect(`{"do": "make key"}`, `{"description":"Sleipnr wizard for dev1","older":"deleted"}`)
	if writes := w.writes(); !slices.Equal(writes, []string{"POST keys", "DELETE keys/kOLD"}) {
		t.Errorf("it did %q", writes)
	}
	w.leave()
}

func TestAnOlderKeyThatStaysIsNoReasonToStop(t *testing.T) {
	for _, code := range []int{http.StatusForbidden, http.StatusInternalServerError} {
		w := newWorld(t).startWizard()
		w.refuses["GET keys"] = code
		w.ask(lendIt)
		w.expect(`{"do": "make key"}`, `{"description":"Sleipnr wizard for dev1","older":"stay"}`)
		w.leave()
	}
}

func TestAKeyThatCouldNotBeSavedIsDeletedAgain(t *testing.T) {
	w := newWorld(t).startWizard()
	w.write("full", "")
	w.ask(lendIt)
	w.expectProblem(`{"do": "make key"}`, "did not save")
	w.leave()
	if writes := w.writes(); !slices.Equal(writes, []string{"POST keys", "DELETE keys/kNEW", "DELETE keys/kLENT"}) {
		t.Errorf("it did %q", writes)
	}
}

func TestAnythingElseIsRefusedBeforeItIsSent(t *testing.T) {
	w := newWorld(t).startWizard()
	for _, pasted := range []string{"", "tskey-client-kA-b", "tskey-api-kA", lentToken + "/../../device", lentToken + `\n`} {
		got := w.ask(`{"do": "lend", "token": "` + pasted + `"}`)
		if !strings.Contains(got, "not an access token") || pasted != "" && strings.Contains(got, pasted) {
			t.Errorf("%q: got %s", pasted, got)
		}
	}
	w.expectProblem(`{"do": "make key"}`, "no access token")
	if problems := w.leave(); problems != "" || len(w.log) > 0 {
		t.Errorf("got %q after %q", problems, w.log)
	}
}

// --- Giving it back ---

func TestAWizardThatStopsInTheMiddleLeavesNoAccessToken(t *testing.T) {
	w := newWorld(t).startWizard()
	w.ask(lendIt)
	if problems := w.leave(); problems != "\nThe access token no longer works.\n" {
		t.Errorf("got %q", problems)
	}
	if writes := w.writes(); !slices.Equal(writes, []string{"DELETE keys/kLENT"}) {
		t.Errorf("it did %q", writes)
	}
}

func TestCtrlCStopsWhatHangsAndStillGivesTheAccessTokenBack(t *testing.T) {
	w := newWorld(t).startWizard()
	w.hangsAt = "GET acl"
	w.ask(lendIt)
	go func() { _, _ = io.WriteString(w.asks, `{"do": "has tag"}`+"\n") }()
	<-w.hung
	w.stop()
	if !w.answers.Scan() || !strings.Contains(w.answers.Text(), "canceled") {
		t.Errorf("got %q", w.answers.Text())
	}
	w.noError(<-w.ended)
	if writes := w.writes(); !slices.Equal(writes, []string{"DELETE keys/kLENT"}) || !strings.Contains(w.problems.String(), "no longer works") {
		t.Errorf("got %q after %q", w.problems.String(), writes)
	}
}

func TestYouAreToldIfTheAccessTokenIsStillThere(t *testing.T) {
	for code, isGone := range map[int]string{http.StatusInternalServerError: "false", http.StatusUnauthorized: "true"} {
		w := newWorld(t).startWizard()
		w.refuses["DELETE keys/kLENT"] = code
		w.ask(lendIt)
		w.expect(`{"do": "give back"}`, isGone)
		w.leave()
	}
	w := newWorld(t).startWizard()
	w.refuses["DELETE keys/kLENT"] = http.StatusInternalServerError
	w.ask(lendIt)
	if problems := w.leave(); !strings.Contains(problems, "Delete the access token yourself") {
		t.Errorf("got %q", problems)
	}
}
