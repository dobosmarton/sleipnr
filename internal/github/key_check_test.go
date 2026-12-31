package github

import (
	"encoding/base64"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
)

const push = "GET /me/app.git/info/refs"

// The site knows the key, which opens one repository.
func siteWithKey(t *testing.T) (*fakegithub.Site, Site) {
	t.Helper()
	fake := fakegithub.Start(t)
	fake.OpenRepository("me/app")
	return fake, Site{Web: fake.Address, API: fake.Address}
}

func TestAGoodKeyHasAnOwnerAndALastDay(t *testing.T) {
	_, site := siteWithKey(t)
	found, err := CheckKey(t.Context(), site, "me/app", key)
	if err != nil || found != (KeyCheck{Login: "me", Expires: "2027-03-30"}) {
		t.Errorf("got %+v, %v", found, err)
	}
}

func TestAKeyWithoutALastDayIsGoodToo(t *testing.T) {
	fake, site := siteWithKey(t)
	fake.Set("GET /user", anything{"login": "me"})
	found, err := CheckKey(t.Context(), site, "me/app", key)
	if err != nil || found != (KeyCheck{Login: "me"}) {
		t.Errorf("got %+v, %v", found, err)
	}
}

// Otherwise the key of anybody could pass as yours.
func TestAnOwnerThatIsMissingIsNoProperAnswer(t *testing.T) {
	for _, said := range []any{anything{}, anything{"login": ""}, anything{"login": 7}, "<html>"} {
		fake, site := siteWithKey(t)
		fake.Set("GET /user", said)
		_, err := CheckKey(t.Context(), site, "me/app", key)
		expectError(t, err, "no proper answer")
	}
}

func TestGitAndTheInterfaceForProgramsGetTheKeyInTheirOwnWay(t *testing.T) {
	fake, site := siteWithKey(t)
	if _, err := CheckKey(t.Context(), site, "me/app", key); err != nil {
		t.Fatal(err)
	}
	forGit := "Basic " + base64.StdEncoding.EncodeToString([]byte("x-access-token:"+key))
	expected := map[string]string{"GET /user": "Bearer " + key, "GET " + app: "Bearer " + key, push: forGit}
	asked := fake.Asked()
	for _, one := range asked {
		if one.SignIn != expected[one.Question] {
			t.Errorf("%s got %q", one.Question, one.SignIn)
		}
	}
	if len(asked) != len(expected) {
		t.Errorf("got %+v", asked)
	}
}

func TestTheProblemIsNamed(t *testing.T) {
	for _, one := range []struct {
		question string
		status   int
		problem  string
	}{
		{"GET /user", 401, "GitHub doesn't accept it"},
		{"GET " + app, 404, "it doesn't open me/app"},
		{"GET " + app, 403, "it doesn't open me/app"},
		{push, 403, "it may not change me/app"},
	} {
		fake, site := siteWithKey(t)
		fake.Set(one.question, fakegithub.Answer{Status: one.status, Content: anything{"message": "no"}})
		found, err := CheckKey(t.Context(), site, "me/app", key)
		if err != nil || found.Problem != one.problem {
			t.Errorf("%s with %d: got %+v, %v", one.question, one.status, found, err)
		}
	}
}

func TestGitHubInTroubleSaysNothingAboutTheKey(t *testing.T) {
	for _, question := range []string{"GET /user", "GET " + app, push} {
		for _, status := range []int{429, 502} {
			fake, site := siteWithKey(t)
			fake.Set(question, fakegithub.Answer{Status: status, Content: anything{}})
			_, err := CheckKey(t.Context(), site, "me/app", key)
			expectError(t, err, "no proper answer")
		}
	}
	_, err := CheckKey(t.Context(), Site{"http://127.0.0.1:1", "http://127.0.0.1:1"}, "me/app", key)
	expectError(t, err, "no proper answer")
}
