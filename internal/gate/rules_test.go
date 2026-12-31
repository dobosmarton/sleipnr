package gate

import (
	"fmt"
	"slices"
	"strings"
	"testing"
	"unicode"
	"unicode/utf8"
)

const own = "refs/heads/agent/fix"

var (
	before = strings.Repeat("a", 40)
	after  = strings.Repeat("b", 40)
)

func TestTheAgentsOwnBranchIsFine(t *testing.T) {
	noError(t, checkName(change{nothing, after, own}))
	noError(t, checkName(change{before, after, own}))
}

func TestEverythingElseIsNot(t *testing.T) {
	for _, ref := range []string{
		"refs/heads/main", "refs/heads/agentx/fix", "refs/heads/Agent/fix", "refs/heads/x/agent/fix",
		"refs/tags/agent/fix", "refs/pull/1/head", "agent/fix",
	} {
		expectError(t, checkName(change{before, after, ref}), ref+" is not yours")
	}
}

func TestANameCanNotHideAnything(t *testing.T) {
	for _, name := range []string{"a\u202eb", "a\u00a0b", "a\xffb"} {
		err := checkName(change{nothing, after, own + name})
		expectError(t, err, "can't be shown")
		if err != nil && readable(err.Error()) != err.Error() {
			t.Errorf("%q: the reason itself can't be shown: %q", name, err)
		}
	}
}

func TestNothingGetsDeleted(t *testing.T) {
	expectError(t, checkName(change{before, nothing, own}), "Only a person deletes")
}

func TestOnlyTheWorkflowsThemselvesAreOutOfBounds(t *testing.T) {
	noError(t, checkPaths([]string{"docs/.github/workflows/a.yml", ".github/dependabot.yml"}))
	for _, inside := range []string{".github/workflows/a.yml", ".github/workflows", ".github"} {
		expectError(t, checkPaths([]string{"a.txt", inside}), "runs: "+inside+".")
	}
}

func TestPullRequestsComeFromTheAgentsOwnBranches(t *testing.T) {
	noError(t, checkSource("agent/fix"))
	expectError(t, checkSource("main"), "is not yours")
	expectError(t, checkSource("someone:agent/fix"), "is not yours")
}

func TestTheAgentWritesOnlyInItsOwnPullRequests(t *testing.T) {
	noError(t, checkWriting("agent/fix", true))
	expectError(t, checkWriting("agent/fix", false), "is not yours")
	expectError(t, checkWriting("fix", true), "is not yours")
}

func TestYouGetAskedAboutNewBranchesAndPrivateFiles(t *testing.T) {
	for _, one := range []struct {
		change   change
		private  []string
		expected bool
	}{
		{change{nothing, after, own}, nil, true},
		{change{before, after, own}, []string{".env"}, true},
		{change{before, after, own}, nil, false},
	} {
		asked, isNeeded := questionAbout(one.change, one.private)
		if isNeeded != one.expected || asked.Branch != "agent/fix" || asked.Commit != after {
			t.Errorf("%+v: got %+v, %v", one, asked, isNeeded)
		}
	}
}

func TestANameCanNotChangeHowTheQuestionLooks(t *testing.T) {
	names := []string{"a\n\x1b[2Jharmless", "b\u202egnp.exe", "c\xff", "ä b"}
	asked, _ := questionAbout(change{before, after, own}, names)
	expected := []string{`"a\n\x1b[2Jharmless"`, `"b\u202egnp.exe"`, `"c\xff"`, "ä b"}
	if !slices.Equal(asked.PrivateFiles, expected) {
		t.Errorf("got %q", asked.PrivateFiles)
	}
}

func TestALongListSaysHowManyAreLeftOut(t *testing.T) {
	var names []string
	for number := range mostFilesShown + 5 {
		names = append(names, fmt.Sprintf("%03d", number))
	}
	asked, _ := questionAbout(change{before, after, own}, names)
	last := asked.PrivateFiles[len(asked.PrivateFiles)-1]
	if len(asked.PrivateFiles) != mostFilesShown+1 || last != "and 5 more" {
		t.Errorf("got %q", asked.PrivateFiles)
	}
}

func FuzzAShownNameIsHarmless(f *testing.F) {
	for _, name := range []string{"a.txt", "a\n\x1b[2J", "b\u202egnp.exe", "c\xff", "ä b", `"quoted"`} {
		f.Add(name)
	}
	f.Fuzz(func(t *testing.T, name string) {
		shown := readable(name)
		if !utf8.ValidString(shown) || strings.ContainsFunc(shown, func(sign rune) bool { return !unicode.IsPrint(sign) }) {
			t.Errorf("%q became %q", name, shown)
		}
	})
}
