package door

import (
	"encoding/json/jsontext"
	"encoding/json/v2"
	"fmt"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

type answered struct {
	Version string         `json:"jsonrpc"`
	ID      any            `json:"id"`
	Result  jsontext.Value `json:"result"`
	Error   *problem       `json:"error"`
}

func talk(t *testing.T, messages ...string) []answered {
	t.Helper()
	var answers strings.Builder
	if err := ServeTools(t.Context(), strings.NewReader(strings.Join(messages, "\n")+"\n"), &answers); err != nil {
		t.Fatal(err)
	}
	var found []answered
	for line := range strings.Lines(answers.String()) {
		var one answered
		if err := json.Unmarshal([]byte(line), &one); err != nil {
			t.Fatal(err)
		}
		found = append(found, one)
	}
	return found
}

func TestItIntroducesItselfAndLeavesNotesUnanswered(t *testing.T) {
	found := talk(t,
		`{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}`,
		`{"jsonrpc": "2.0", "method": "notifications/initialized"}`,
		`{"jsonrpc": "2.0", "id": "two", "method": "ping"}`,
	)
	if len(found) != 2 || found[0].ID != 1.0 || found[1].ID != "two" || found[1].Version != "2.0" {
		t.Fatalf("got %+v", found)
	}
	if !strings.Contains(string(found[0].Result), `"capabilities":{"tools":{}}`) || string(found[1].Result) != "{}" {
		t.Errorf("got %s and %s", found[0].Result, found[1].Result)
	}
}

func TestItRefusesWhatItDoesNotKnow(t *testing.T) {
	for message, code := range map[string]int{
		`"method": "tools/other"`:                                                             noSuchMethod,
		`"method": "tools/call"`:                                                              wrongParameters,
		`"method": "tools/call", "params": {"name": "confirm_push"}`:                          wrongParameters,
		`"method": "tools/call", "params": {"name": "other", "arguments": {}}`:                wrongParameters,
		`"method": "tools/call", "params": {"name": "git-receive-pack", "arguments": {}}`:     wrongParameters,
		`"method": "tools/call", "params": {"name": "confirm_push", "arguments": ["a list"]}`: wrongParameters,
	} {
		found := talk(t, `{"id": 7, `+message+`}`)
		if len(found) != 1 || found[0].Error == nil || found[0].Error.Code != code || found[0].Result != nil {
			t.Errorf("%s: got %+v", message, found)
		}
	}
}

func TestALineThatMakesNoSenseEndsNothing(t *testing.T) {
	for _, line := range []string{"", "{", "[]", `{"id": 1, "method": 7}`, `{"id": 1, "id": 2, "method": "ping"}`} {
		found := talk(t, line, `{"id": 3, "method": "ping"}`)
		if len(found) != 2 || found[0].Error == nil || found[0].Error.Code != unreadable || found[1].ID != 3.0 {
			t.Errorf("%q: got %+v", line, found)
		}
	}
}

func callConfirmPush(t *testing.T) toolResult {
	t.Helper()
	found := talk(t, `{"id": 7, "method": "tools/call", "params": {"name": "confirm_push", "arguments": `+
		`{"repository": "me/app", "do": "git-receive-pack"}}}`)
	var result toolResult
	if err := json.Unmarshal(found[0].Result, &result); err != nil || len(result.Content) != 1 {
		t.Fatalf("got %+v, %v", found, err)
	}
	return result
}

func TestAWishIsPassedOnUnderItsOwnName(t *testing.T) {
	first := startGate(t, `{"text": "a <b>"}`+"\n")
	result := callConfirmPush(t)
	if result.IsError || result.Content[0] != (content{"text", `{"text": "a <b>"}`}) {
		t.Errorf("got %+v", result)
	}
	// What the agent gives can't change what the tool is.
	if line := <-first; line != `{"do":"confirm_push","repository":"me/app"}`+"\n" {
		t.Errorf("the gatekeeper got %q", line)
	}
}

func TestTheAgentReadsWhyNot(t *testing.T) {
	startGate(t, string(protocol.EncodeRefusal("Not yours.")))
	if result := callConfirmPush(t); !result.IsError || result.Content[0].Text != "Not yours." {
		t.Errorf("got %+v", result)
	}
	t.Setenv(PlaceVariable, filepath.Join(t.TempDir(), "none"))
	if result := callConfirmPush(t); !result.IsError || !strings.Contains(result.Content[0].Text, "can't be reached") {
		t.Errorf("got %+v", result)
	}
}

func TestOnlyAPersonMergesClosesOrApproves(t *testing.T) {
	var names []string
	for _, one := range tools {
		names = append(names, string(one.Name))
	}
	expected := []string{
		"confirm_push", "list_pull_requests", "read_pull_request", "open_pull_request", "change_pull_request",
		"comment_on_pull_request",
	}
	if !slices.Equal(names, expected) {
		t.Errorf("got %q", names)
	}
}

// Without this mark, the agent could answer for you.
func TestOnlyYourYesToAPushIsAskedForEveryTime(t *testing.T) {
	for _, one := range tools {
		isMarked := reflect.DeepEqual(one.Meta, map[string]any{"anthropic/requiresUserInteraction": true})
		if isMarked != (one.Name == protocol.ConfirmPush) {
			t.Errorf("%s has %v", one.Name, one.Meta)
		}
	}
}

func TestWhatHasToBeGivenIsAlsoDescribed(t *testing.T) {
	for _, one := range tools {
		for _, name := range one.Input.Required {
			if _, isDescribed := one.Input.Properties[name]; !isDescribed {
				t.Errorf("%s needs %s, and doesn't describe it", one.Name, name)
			}
		}
	}
	needed := fmt.Sprint(tools[3].Input.Required, tools[4].Input.Required)
	if needed != "[repository branch title text] [repository number]" {
		t.Errorf("got %s", needed)
	}
}
