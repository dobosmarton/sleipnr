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

func TestABannedWordCountsHoweverItIsWritten(t *testing.T) {
	for _, text := range []string{
		"Robot", "Ask the ROBOT.", "Fix\n\nHelped-By: robot <robot@example.com>", "Change robot.md", "robot_arm", "robot's",
	} {
		expectError(t, checkMessages([]message{{"abc1234", text}}, []string{"other", "robot"}), "abc1234 (robot)")
	}
}

func TestALongerWordIsAnotherOne(t *testing.T) {
	for _, text := range []string{"", "Add robots", "Fix the microrobot", "Add robot2", "ro bot"} {
		noError(t, checkMessages([]message{{"abc1234", text}}, []string{"robot"}))
	}
}

func TestSeveralWordsCountOnlyTogether(t *testing.T) {
	banned := []string{"made with robot"}
	expectError(t, checkMessages([]message{{"abc1234", "Fix\n\nMade with\n[Robot](x)"}}, banned), "(made with robot)")
	noError(t, checkMessages([]message{{"abc1234", "Made robot with care"}, {"def5678", "with robot"}}, banned))
}

func TestWithoutBannedWordsAMessageCanSayAnything(t *testing.T) {
	noError(t, checkMessages([]message{{"abc1234", "robot"}}, nil))
}

func TestTheAgentHearsWhichCommitsSayWhat(t *testing.T) {
	messages := []message{{"ccc", "robot and arm"}, {"bbb", "fine"}, {"aaa", "arm"}}
	expectError(t, checkMessages(messages, []string{"arm", "robot"}), "have them: aaa (arm), ccc (arm, robot).")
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

func TestYouGetAskedAboutNewBranches(t *testing.T) {
	other := branches + "agent/other"
	found := questionsAbout([]change{{nothing, after, own}, {before, after, other}})
	if !slices.Equal(found, []question{{"agent/fix", after}}) {
		t.Errorf("got %+v", found)
	}
}

func TestPrivateFilesStayPrivate(t *testing.T) {
	for _, one := range []change{{nothing, after, own}, {before, after, own}} {
		noError(t, checkPrivate(one, nil))
		expectError(t, checkPrivate(one, []string{"notes", ".env"}), "agent/fix has private files or copies of them: .env, notes.")
	}
}

func TestANameCanNotChangeHowTheTextAroundItLooks(t *testing.T) {
	names := []string{"a\n\x1b[2Jharmless", "b\u202egnp.exe", "c\xff", "ä b"}
	expected := []string{`"a\n\x1b[2Jharmless"`, `"b\u202egnp.exe"`, `"c\xff"`, "ä b"}
	if found := shown(names); !slices.Equal(found, expected) {
		t.Errorf("got %q", found)
	}
}

func TestALongListSaysHowManyAreLeftOut(t *testing.T) {
	var names []string
	for number := range mostShown + 5 {
		names = append(names, fmt.Sprintf("%03d", number))
	}
	found := shown(names)
	if len(found) != mostShown+1 || found[mostShown] != "and 5 more" {
		t.Errorf("got %q", found)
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
