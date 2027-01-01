package gate

import (
	"encoding/json/v2"
	"maps"
	"os"
	"slices"
	"strings"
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
		{protocol.ChangePullRequest, `{"number": 7, "title": " "}`},
		{protocol.ChangePullRequest, `{"number": 7, "title": "a", "text": ""}`},
		{protocol.ChangePullRequest, `{"title": "a"}`},
		{protocol.CommentOnPullRequest, `{"number": 7, "text": ["a"]}`},
		{protocol.CommentOnPullRequest, `{"number": 7, "text": " "}`},
		{protocol.CommentOnPullRequest, `{"text": "a"}`},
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

func TestEachWishAsksGitHubForWhatItSays(t *testing.T) {
	for _, one := range []struct {
		wish     protocol.Wish
		details  string
		question string
		content  anything
	}{
		{protocol.ListPullRequests, `{}`, app + "/pulls", nil},
		{protocol.ReadPullRequest, `{"number": 7}`, app + "/pulls/7", nil},
		{protocol.ChangePullRequest, `{"number": 7, "title": "a"}`, "PATCH /repos/me/app/pulls/7", anything{"title": "a"}},
		{protocol.ChangePullRequest, `{"number": 7, "text": "b"}`, "PATCH /repos/me/app/pulls/7", anything{"body": "b"}},
		{protocol.CommentOnPullRequest, `{"number": 7, "text": "c"}`, "POST /repos/me/app/issues/7/comments", anything{"body": "c"}},
	} {
		site := siteWithPullRequests(t)
		noError(t, wishFor(t, newSettings(t, site.Address), one.wish, one.details))
		isIt := func(asked fakegithub.Asked) bool {
			return asked.Question == one.question && maps.Equal(asked.Content, one.content)
		}
		if !slices.ContainsFunc(site.Asked(), isIt) {
			t.Errorf("%s with %s asked %+v", one.wish, one.details, site.Asked())
		}
	}
}

// siteWithPullRequests has the agent's own with the number 7, and a person's with the number 8.
func siteWithPullRequests(t *testing.T) *fakegithub.Site {
	t.Helper()
	site := fakegithub.Start(t)
	site.Set(app, anything{"default_branch": "main"})
	site.Set(app+"/pulls", []any{})
	site.Set(app+"/pulls/7", onGitHub("agent/fix", named("me/app")))
	site.Set(app+"/pulls/8", onGitHub("fix", named("me/app")))
	for _, number := range []string{"7", "8"} {
		for _, path := range []string{"/pulls/" + number + "/reviews", "/issues/" + number + "/comments", "/pulls/" + number + "/comments"} {
			site.Set(app+path, []any{})
		}
		site.Set("PATCH /repos/me/app/pulls/"+number, onGitHub("agent/fix", nil))
		site.Set("POST /repos/me/app/issues/"+number+"/comments", anything{"html_url": address})
	}
	site.Set("POST /repos/me/app/pulls", onGitHub("agent/fix", nil))
	return site
}

// Whatever an agent sends, it writes only in its own pull requests, and opens them only from its
// own branches.
func FuzzAnAgentWritesOnlyInItsOwn(f *testing.F) {
	for _, line := range []string{
		`{"do": "open_pull_request", "repository": "me/app", "branch": "agent/fix", "title": "a", "text": "b"}`,
		`{"do": "open_pull_request", "repository": "me/app", "branch": "main", "title": "a", "text": "b", "draft": false}`,
		`{"do": "change_pull_request", "repository": "me/app", "number": 7, "title": "a"}`,
		`{"do": "change_pull_request", "repository": "me/app", "number": 8, "title": "a"}`,
		`{"do": "comment_on_pull_request", "repository": "me/app", "number": 8, "text": "a"}`,
		`{"do": "comment_on_pull_request", "repository": "me/app/../other", "number": 7, "text": "a"}`,
	} {
		f.Add([]byte(line))
	}
	f.Fuzz(func(t *testing.T, line []byte) {
		var request protocol.Request
		if json.Unmarshal(line, &request) != nil {
			return
		}
		site := siteWithPullRequests(t)
		_, _ = carryOut(t.Context(), request, line, newSettings(t, site.Address)) // most of it is refused
		for _, written := range site.Written() {
			switch branch, _ := written.Content["head"].(string); written.Question {
			case "PATCH /repos/me/app/pulls/7", "POST /repos/me/app/issues/7/comments":
			case "POST /repos/me/app/pulls":
				if !strings.HasPrefix(branch, "agent/") {
					t.Errorf("it opened one from %q", branch)
				}
			default:
				t.Errorf("it wrote %+v", written)
			}
		}
	})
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
