package gate

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

var asked = question{"agent/fix", after, []string{".env"}}

func isYes(t *testing.T, given answers, q question) bool {
	t.Helper()
	yes, err := given.isYes(q)
	noError(t, err)
	return yes
}

func TestWithoutAYesItIsANo(t *testing.T) {
	if isYes(t, answers{filepath.Join(t.TempDir(), "none")}, asked) {
		t.Error("nobody said yes")
	}
}

func TestAYesIsForExactlyOneQuestion(t *testing.T) {
	given := answers{filepath.Join(t.TempDir(), "answers")}
	noError(t, given.sayYes(asked))
	if !isYes(t, given, asked) {
		t.Error("the yes got lost")
	}
	for _, other := range []question{
		{"agent/other", asked.Commit, asked.PrivateFiles},
		{asked.Branch, before, asked.PrivateFiles},
		{asked.Branch, asked.Commit, []string{}},
		{asked.Branch, asked.Commit, []string{".env", "notes"}},
	} {
		if isYes(t, given, other) {
			t.Errorf("nobody said yes to %+v", other)
		}
	}
}

func TestAYesWorksOnce(t *testing.T) {
	given := answers{t.TempDir()}
	noError(t, given.sayYes(asked))
	noError(t, given.forget(asked))
	if isYes(t, given, asked) {
		t.Error("it still counts")
	}
	noError(t, given.forget(asked)) // another connection may have been faster
}

func TestAnOldYesCountsNoMoreAndGetsCleanedUp(t *testing.T) {
	given := answers{t.TempDir()}
	noError(t, given.sayYes(asked))
	note, err := given.noteOf(asked)
	noError(t, err)
	makeOlder(t, note, yesLasts+time.Second)
	if isYes(t, given, asked) {
		t.Error("it still counts")
	}
	noError(t, given.sayYes(question{"agent/other", before, nil}))
	if _, err := os.Stat(note); !os.IsNotExist(err) {
		t.Errorf("it is still there: %v", err)
	}
	noError(t, given.sayYes(asked))
	if !isYes(t, given, asked) {
		t.Error("the new yes doesn't count")
	}
}

func TestTheSameYesAgainStartsAnew(t *testing.T) {
	given := answers{t.TempDir()}
	noError(t, given.sayYes(asked))
	note, err := given.noteOf(asked)
	noError(t, err)
	makeOlder(t, note, yesLasts/2)
	noError(t, given.sayYes(asked))
	details, err := os.Stat(note)
	noError(t, err)
	if age := time.Since(details.ModTime()); age > time.Minute {
		t.Errorf("it is %v old", age)
	}
}

func makeOlder(t *testing.T, note string, by time.Duration) {
	t.Helper()
	then := time.Now().Add(-by)
	noError(t, os.Chtimes(note, then, then))
}
