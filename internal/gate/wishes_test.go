package gate

import (
	"os"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// wishFor asks as the gate does after it has read who asks for what.
func wishFor(t *testing.T, s *settings, wish protocol.Wish, details string) error {
	t.Helper()
	_, err := carryOut(t.Context(), protocol.Request{Do: wish, Repository: "me/app"}, []byte(details), s)
	return err
}

func TestWrongDetailsReachNothing(t *testing.T) {
	site := fakegithub.Start(t)
	s := newSettings(t, site.Address)
	for _, one := range []struct {
		wish    protocol.Wish
		details string
	}{
		{protocol.ConfirmPush, `{"branch": "agent/fix"}`},
		{protocol.ConfirmPush, `{"branch": 1, "commit": "abc"}`},
		{protocol.ConfirmPush, `{"branch": "agent/fix", "Commit": "abc"}`},
		{protocol.ConfirmPush, `{"branch": "agent/fix", "commit": "yours", "commit": "theirs"}`},
		{protocol.ReadPullRequest, `{}`},
		{protocol.ReadPullRequest, `{"number": "7/merge"}`},
		{protocol.ReadPullRequest, `{"number": -7}`},
		{protocol.ReadPullRequest, `{"number": true}`},
		{protocol.OpenPullRequest, `{"branch": "agent/fix", "title": " ", "text": "a"}`},
		{protocol.OpenPullRequest, `{"branch": "agent/fix", "title": "a", "text": "a", "draft": "no"}`},
		{protocol.ChangePullRequest, `{"number": 7}`},
		{protocol.ChangePullRequest, `{"number": 7, "title": null}`},
		{protocol.ChangePullRequest, `{"number": 7, "state": "closed"}`},
		{protocol.CommentOnPullRequest, `{"number": 7, "text": ["a"]}`},
		{"merge_pull_request", `{"number": 7}`},
	} {
		if err := wishFor(t, s, one.wish, one.details); err == nil {
			t.Errorf("%s with %s passed", one.wish, one.details)
		}
	}
	if len(site.Asked()) > 0 {
		t.Errorf("GitHub was asked: %+v", site.Asked())
	}
	if _, err := os.Stat(s.State); !os.IsNotExist(err) {
		t.Errorf("something was saved: %v", err)
	}
}

// A conversation keeps the tools that it started with, also after the server got newer ones.
func TestAYesFromAnOlderToolCounts(t *testing.T) {
	s := newSettings(t, fakegithub.Start(t).Address)
	details := `{"branch": "agent/fix", "commit": "` + after + `", "private_files": []}`
	noError(t, wishFor(t, s, protocol.ConfirmPush, details))
	if !isYes(t, answersAbout(s, "me/app"), asked) {
		t.Error("the yes got lost")
	}
}

func TestADraftIsTheUsualForm(t *testing.T) {
	for draft, expected := range map[string]bool{"": true, `, "draft": true`: true, `, "draft": false`: false} {
		site := fakegithub.Start(t)
		site.Set(app, anything{"default_branch": "main"})
		site.Set("POST /repos/me/app/pulls", onGitHub("agent/fix", nil))
		details := `{"branch": "agent/fix", "title": "a", "text": "b"` + draft + `}`
		noError(t, wishFor(t, newSettings(t, site.Address), protocol.OpenPullRequest, details))
		if sent := site.Written()[0].Content["draft"]; sent != expected {
			t.Errorf("with %q it is %v", draft, sent)
		}
	}
}
