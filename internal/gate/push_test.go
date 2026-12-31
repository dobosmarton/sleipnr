package gate

import (
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
	"github.com/dobosmarton/sleipnr/internal/github"
)

func TestOnlyAClearAnswerMakesItPrivate(t *testing.T) {
	for _, one := range []struct {
		facts    any
		expected bool
	}{
		{anything{"private": true}, false},
		{anything{"private": false}, true},
		{anything{"private": "true"}, true},
		{anything{"private": nil}, true},
		{anything{}, true},
		{[]any{}, true},
		{"null", true},
		{"not JSON", true},
		{fakegithub.Answer{Status: 404, Content: anything{}}, true},
	} {
		site := fakegithub.Start(t)
		site.Set(app, one.facts)
		if found, err := isPublic(t.Context(), github.NewAPI(site.Address, "me/app", madeUp)); err != nil || found != one.expected {
			t.Errorf("%v: got %v, %v", one.facts, found, err)
		}
	}
}

func TestAKeyThatExpiredAsksYouNothing(t *testing.T) {
	site := fakegithub.Start(t)
	site.Set(app, fakegithub.Answer{Status: 401, Content: anything{"message": "Bad credentials"}})
	if _, err := isPublic(t.Context(), github.NewAPI(site.Address, "me/app", madeUp)); !errors.Is(err, github.ErrKeyRefused) {
		t.Errorf("got %v", err)
	}
}

func TestEachBranchOfAPushIsALine(t *testing.T) {
	// The second name has a space that isn't one for Git.
	strange := own + "\u00a0b"
	lines := fmt.Sprintf("%s %s %s\n%[1]s %[2]s %[4]s\n", before, after, own, strange)
	found, err := readChanges(strings.NewReader(lines))
	if err != nil || !slices.Equal(found, []change{{before, after, own}, {before, after, strange}}) {
		t.Errorf("got %+v, %v", found, err)
	}
	_, err = readChanges(strings.NewReader("half\n"))
	expectError(t, err, "unexpected")
}
