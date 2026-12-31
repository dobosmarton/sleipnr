package gate

import (
	"encoding/json/v2"
	"reflect"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
	"github.com/dobosmarton/sleipnr/internal/github"
)

const address = "https://github.com/me/app/pull/7"

var (
	draftOne = proposal{"agent/fix", "Fix", "Why", true}
	readyOne = proposal{"agent/fix", "Fix", "Why", false}
)

// onGitHub is as GitHub describes one, with a few of the many facts that nobody needs here.
func onGitHub(branch string, home any) anything {
	return anything{
		"number": 7, "title": "Fix", "body": "Why", "state": "open", "merged": false, "mergeable": true,
		"draft": false, "html_url": address, "node_id": "x",
		"user": anything{"login": "me", "id": 1},
		"head": anything{"ref": branch, "sha": "abc", "repo": home},
		"base": anything{"ref": "main", "sha": "def"},
	}
}

func named(repository string) anything { return anything{"full_name": repository} }

func openPullRequests(t *testing.T) (*fakegithub.Site, pullRequests) {
	t.Helper()
	site := fakegithub.Start(t)
	site.Set(app, anything{"default_branch": "develop"})
	site.Set(app+"/pulls/7", onGitHub("agent/fix", named("me/app")))
	return site, pullRequests{github.NewAPI(site.Address, "me/app", madeUp)}
}

// expectJSON compares what the agent gets.
func expectJSON(t *testing.T, found any, expected string) {
	t.Helper()
	text, err := json.Marshal(found)
	noError(t, err)
	var got, wanted any
	noError(t, json.Unmarshal(text, &got))
	noError(t, json.Unmarshal([]byte(expected), &wanted))
	if !reflect.DeepEqual(got, wanted) {
		t.Errorf("got %s", text)
	}
}

func expectWritten(t *testing.T, site *fakegithub.Site, expected ...fakegithub.Asked) {
	t.Helper()
	written := site.Written()
	for number := range written {
		written[number].SignIn = ""
	}
	if len(written)+len(expected) > 0 && !reflect.DeepEqual(written, expected) {
		t.Errorf("got %+v", written)
	}
}

func TestTheListSaysWhatEachOneIs(t *testing.T) {
	site, all := openPullRequests(t)
	site.Set(app+"/pulls", []any{onGitHub("agent/fix", nil)})
	found, err := all.listOpen(t.Context())
	noError(t, err)
	expectJSON(t, found, `{"pull_requests": [{"number": 7, "title": "Fix", "author": "me",
		"branch": "agent/fix", "into": "main", "is_draft": false, "address": "`+address+`"}]}`)
}

func TestAnEmptyListIsStillAList(t *testing.T) {
	site, all := openPullRequests(t)
	site.Set(app+"/pulls", []any{})
	found, err := all.listOpen(t.Context())
	noError(t, err)
	expectJSON(t, found, `{"pull_requests": []}`)
}

func TestReadingOneShowsWhatOthersSaid(t *testing.T) {
	site, all := openPullRequests(t)
	ann := anything{"login": "ann"}
	site.Set(app+"/actions/runs", anything{"workflow_runs": []any{
		anything{"name": "Tests", "status": "completed", "conclusion": "failure", "html_url": "x"},
		anything{"name": "Build", "status": "queued", "conclusion": nil},
	}})
	site.Set(app+"/pulls/7/reviews", []any{anything{"user": ann, "state": "CHANGES_REQUESTED", "body": "Almost"}})
	site.Set(app+"/issues/7/comments", []any{
		anything{"user": ann, "created_at": "2026-12-30", "body": "Hi"},
		anything{"user": nil, "body": "The account of this one is gone"},
	})
	site.Set(app+"/pulls/7/comments", []any{anything{"user": ann, "path": "a.txt", "line": 3, "body": "Typo"}})
	found, err := all.read(t.Context(), 7)
	noError(t, err)
	expectJSON(t, found, `{
		"number": 7, "title": "Fix", "author": "me", "branch": "agent/fix", "into": "main", "is_draft": false,
		"address": "`+address+`", "text": "Why", "state": "open", "can_be_merged": true,
		"tests": [
			{"name": "Tests", "result": "failure", "address": "x"},
			{"name": "Build", "result": "queued", "address": ""}
		],
		"reviews": [{"author": "ann", "state": "CHANGES_REQUESTED", "text": "Almost"}],
		"comments": [
			{"author": "ann", "created_at": "2026-12-30", "text": "Hi"},
			{"author": "", "text": "The account of this one is gone"}
		],
		"comments_on_lines": [{"author": "ann", "path": "a.txt", "line": 3, "text": "Typo"}]
	}`)
}

func TestReadingWorksWithoutTheRightToSeeTests(t *testing.T) {
	site, all := openPullRequests(t)
	merged := onGitHub("agent/fix", nil)
	merged["merged"], merged["mergeable"] = true, nil
	site.Set(app+"/pulls/7", merged)
	site.Set(app+"/actions/runs", fakegithub.Answer{Status: 403, Content: anything{"message": "No right"}})
	for _, path := range []string{"/pulls/7/reviews", "/issues/7/comments", "/pulls/7/comments"} {
		site.Set(app+path, []any{})
	}
	found, err := all.read(t.Context(), 7)
	noError(t, err)
	whole, isWhole := found.(wholePullRequest)
	if !isWhole || whole.State != "merged" || whole.CanBeMerged != nil {
		t.Errorf("got %+v", found)
	}
	if reason, isText := whole.Tests.(string); !isText || !strings.Contains(reason, "(403). No right") {
		t.Errorf("got %v", whole.Tests)
	}
}

func TestANewOneGoesIntoTheMainBranch(t *testing.T) {
	for _, wanted := range []proposal{draftOne, readyOne} {
		site, all := openPullRequests(t)
		site.Set("POST /repos/me/app/pulls", onGitHub("agent/fix", nil))
		found, err := all.open(t.Context(), wanted)
		noError(t, err)
		if one, isOne := found.(openedPullRequest); !isOne || one.Address != address || one.Next != opened {
			t.Errorf("got %+v", found)
		}
		expectWritten(t, site, fakegithub.Asked{Question: "POST /repos/me/app/pulls", Content: anything{
			"head": "agent/fix", "base": "develop", "title": "Fix", "body": "Why", "draft": wanted.isDraft,
		}})
	}
}

// GitHub does this in a private repository on its free plan.
func TestItOpensANormalOneWhereGitHubHasNoDrafts(t *testing.T) {
	site, all := openPullRequests(t)
	site.Set("POST /repos/me/app/pulls", func(sent anything) any {
		if sent["draft"] == true {
			said := "Draft pull requests are not supported in this repository."
			return fakegithub.Answer{Status: 422, Content: anything{"message": said}}
		}
		return onGitHub("agent/fix", nil)
	})
	found, err := all.open(t.Context(), draftOne)
	noError(t, err)
	if one, isOne := found.(openedPullRequest); !isOne || one.Next != openedWithoutDraft {
		t.Errorf("got %+v", found)
	}
	written := site.Written()
	if len(written) != 2 || written[0].Content["draft"] != true || written[1].Content["draft"] != false {
		t.Errorf("got %+v", written)
	}
}

func TestItNeverTriesTwiceAfterAnotherReason(t *testing.T) {
	site, all := openPullRequests(t)
	said := anything{"message": "A pull request already exists."}
	site.Set("POST /repos/me/app/pulls", fakegithub.Answer{Status: 422, Content: said})
	_, err := all.open(t.Context(), draftOne)
	expectError(t, err, "already exists")
	if len(site.Written()) != 1 {
		t.Errorf("got %+v", site.Written())
	}
}

func TestNothingIsAskedForABranchOfSomeoneElse(t *testing.T) {
	site, all := openPullRequests(t)
	_, err := all.open(t.Context(), proposal{"main", "Fix", "Why", true})
	expectError(t, err, "is not yours")
	if len(site.Asked()) > 0 {
		t.Errorf("got %+v", site.Asked())
	}
}

func TestTheAgentWritesInItsOwn(t *testing.T) {
	site, all := openPullRequests(t)
	// GitHub may write the name of the repository differently.
	site.Set(app+"/pulls/7", onGitHub("agent/fix", named("Me/App")))
	site.Set("PATCH /repos/me/app/pulls/7", onGitHub("agent/fix", nil))
	site.Set("POST /repos/me/app/issues/7/comments", anything{"html_url": address + "#1"})
	title, text := "Better", "New"
	for _, texts := range []newTexts{{&title, &text}, {Title: &title}} {
		_, err := all.change(t.Context(), 7, texts)
		noError(t, err)
	}
	found, err := all.comment(t.Context(), 7, "Done")
	noError(t, err)
	expectJSON(t, found, `{"address": "`+address+`#1"}`)
	expectWritten(t, site,
		fakegithub.Asked{Question: "PATCH /repos/me/app/pulls/7", Content: anything{"title": title, "body": text}},
		fakegithub.Asked{Question: "PATCH /repos/me/app/pulls/7", Content: anything{"title": title}},
		fakegithub.Asked{Question: "POST /repos/me/app/issues/7/comments", Content: anything{"body": "Done"}},
	)
}

func TestTheAgentNeverWritesInThoseOfOthers(t *testing.T) {
	for name, found := range map[string]anything{
		"a person's branch":                  onGitHub("fix", named("me/app")),
		"the same name in a copy":            onGitHub("agent/fix", named("stranger/app")),
		"the copy is gone":                   onGitHub("agent/fix", nil),
		"GitHub leaves out where it is from": {"number": 7},
	} {
		site, all := openPullRequests(t)
		site.Set(app+"/pulls/7", found)
		title := "Better"
		_, err1 := all.change(t.Context(), 7, newTexts{Title: &title})
		_, err2 := all.comment(t.Context(), 7, "Done")
		if err1 == nil || err2 == nil || len(site.Written()) > 0 {
			t.Errorf("%s: %v, %v, %+v", name, err1, err2, site.Written())
		}
	}
}

func TestNothingIsOpenedIfGitHubDoesNotNameTheMainBranch(t *testing.T) {
	site, all := openPullRequests(t)
	site.Set(app, anything{})
	_, err := all.open(t.Context(), draftOne)
	expectError(t, err, "which branch is the main one")
	expectWritten(t, site)
}
