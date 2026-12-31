package github

import (
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
)

const (
	key = "made-up"
	app = "/repos/me/app"
)

type anything = map[string]any

type numbered struct {
	Number int `json:"number"`
}

func open(t *testing.T) (*fakegithub.Site, *API) {
	t.Helper()
	site := fakegithub.Start(t)
	return site, NewAPI(site.Address, "me/app", key)
}

func TestItAsksWithTheKeyOfTheRepository(t *testing.T) {
	site, api := open(t)
	site.Set("GET "+app, anything{})
	for _, one := range []*API{api, NewAPI(site.Address, "me/app", "")} {
		if err := one.Get(t.Context(), "", &anything{}); err != nil {
			t.Fatal(err)
		}
	}
	asked := site.Asked()
	if asked[0].SignIn != "Bearer made-up" || asked[1].SignIn != "" {
		t.Errorf("got %+v", asked)
	}
}

// Also if the other address is on the same computer, where Go itself would send it along.
func TestTheKeyStaysAtTheAddressItIsFor(t *testing.T) {
	site, api := open(t)
	site.Set("GET "+app, fakegithub.Answer{Status: 301, Location: "/repos/me/moved"})
	site.Set("GET /repos/me/moved", fakegithub.Answer{Status: 302, Location: "/repos/me/renamed"})
	site.Set("GET /repos/me/renamed", anything{})
	if err := api.Get(t.Context(), "", &anything{}); err != nil {
		t.Fatal(err)
	}
	asked := site.Asked()
	if len(asked) != 3 || asked[0].SignIn == "" || asked[1].SignIn != "" || asked[2].SignIn != "" {
		t.Errorf("got %+v", asked)
	}
}

func TestAnEndlessWayIsAnError(t *testing.T) {
	site, api := open(t)
	site.Set("GET "+app, fakegithub.Answer{Status: 302, Location: app})
	expectError(t, api.Get(t.Context(), "", &anything{}), "only sends us somewhere else")
}

func TestAChangeIsNotSentToAnotherAddress(t *testing.T) {
	site, api := open(t)
	site.Set("POST "+app+"/pulls", fakegithub.Answer{Status: 307, Location: "/elsewhere"})
	expectError(t, api.Send(t.Context(), "POST", "/pulls", anything{}, &anything{}), "GitHub says no (307).")
	if len(site.Asked()) != 1 {
		t.Errorf("got %+v", site.Asked())
	}
}

func TestLongListsComeCompletely(t *testing.T) {
	for _, amount := range []int{0, 1, 100, 250} {
		site, api := open(t)
		list := []any{}
		for number := range amount {
			list = append(list, numbered{number})
		}
		site.Set("GET "+app+"/pulls", list)
		found, err := All[numbered](t.Context(), api, "/pulls")
		if err != nil || len(found) != amount || (amount > 0 && found[amount-1].Number != amount-1) {
			t.Errorf("got %d of %d, %v", len(found), amount, err)
		}
	}
}

func TestTheReasonOfGitHubGetsThrough(t *testing.T) {
	for _, detail := range []any{anything{"message": "It exists."}, "It exists."} {
		site, api := open(t)
		said := anything{"message": "Validation Failed", "errors": []any{detail, anything{"code": "custom"}}}
		site.Set("POST "+app+"/pulls", fakegithub.Answer{Status: 422, Content: said})
		err := api.Send(t.Context(), "POST", "/pulls", anything{}, &anything{})
		if err == nil || err.Error() != "GitHub says no (422). Validation Failed It exists." {
			t.Errorf("got %v", err)
		}
	}
}

func TestDetailsInAnotherFormHideNothing(t *testing.T) {
	site, api := open(t)
	said := anything{"message": "Validation Failed", "errors": "It exists."}
	site.Set("POST "+app+"/pulls", fakegithub.Answer{Status: 422, Content: said})
	expectError(t, api.Send(t.Context(), "POST", "/pulls", anything{}, &anything{}), "Validation Failed")
}

func TestNoProperAnswerIsAnError(t *testing.T) {
	for _, answer := range []fakegithub.Answer{
		{Status: 502, Content: "<html>"},
		{Content: "no JSON"},
		{Content: []any{"a list"}},
		{Status: 500, Content: []any{"a list"}},
	} {
		site, api := open(t)
		site.Set("GET "+app, answer)
		expectError(t, api.Get(t.Context(), "", &anything{}), "GitHub")
	}
}

func TestAKeyThatExpiredIsCalledSo(t *testing.T) {
	site, api := open(t)
	site.Set("GET "+app, fakegithub.Answer{Status: 401, Content: anything{"message": "Bad credentials"}})
	if err := api.Get(t.Context(), "", &anything{}); !errors.Is(err, ErrKeyRefused) {
		t.Errorf("got %v", err)
	}
}

func TestNobodyThereIsAnErrorWithoutTheKey(t *testing.T) {
	err := NewAPI("http://127.0.0.1:1", "me/app", key).Get(t.Context(), "", &anything{})
	expectError(t, err, "no proper answer")
	if strings.Contains(fmt.Sprintf("%+v", err), key) {
		t.Error("the key is in the message")
	}
}

func expectError(t *testing.T, err error, part string) {
	t.Helper()
	if err == nil || !strings.Contains(err.Error(), part) {
		t.Errorf("got %v instead of %q", err, part)
	}
}
