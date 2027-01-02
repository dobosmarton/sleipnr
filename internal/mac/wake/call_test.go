package wake

import (
	"encoding/json/v2"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// function answers as the one in AWS does, and has the address of it on this Mac.
func function(t *testing.T, answer http.HandlerFunc) (address string) {
	t.Helper()
	server := httptest.NewServer(answer)
	t.Cleanup(server.Close)
	return server.URL
}

func TestTheServerIsWokenWithTheSecret(t *testing.T) {
	address := function(t, func(w http.ResponseWriter, r *http.Request) {
		var sent map[string]string
		if err := json.UnmarshalRead(r.Body, &sent); err != nil || r.Method != http.MethodPost {
			t.Errorf("got %s, %v", r.Method, err)
		}
		if len(sent) != 2 || sent["secret"] != "the-secret" || sent["from"] != "Mac" {
			w.WriteHeader(http.StatusForbidden)
			_, _ = io.WriteString(w, "Refused.")
			return
		}
		_, _ = io.WriteString(w, "dev1 is waking up.")
	})
	h := newHome(t)
	h.isApplied(access{"the-secret", address})
	h.noError(h.Now(t.Context()))
	if h.said.String() != "dev1 is waking up.\n" {
		t.Errorf("it said %q", h.said)
	}
	if said, err := call(t.Context(), access{"another", address}); err == nil || err.Error() != "Refused." {
		t.Errorf("got %q, %v", said, err)
	}
}

func TestNobodyElseGetsTheSecret(t *testing.T) {
	elsewhere := function(t, func(_ http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(r.Body)
		t.Errorf("another server got %q, %v", body, err)
	})
	for _, status := range []int{http.StatusFound, http.StatusTemporaryRedirect} { // the second one would send it again
		address := function(t, func(w http.ResponseWriter, r *http.Request) { http.Redirect(w, r, elsewhere, status) })
		if said, err := call(t.Context(), access{"the-secret", address}); err == nil {
			t.Errorf("%d: got %q", status, said)
		}
	}
}

func TestProblemsNameNeitherTheAddressNorTheSecret(t *testing.T) {
	silent := function(t, func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusBadGateway) })
	brokenOff := function(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", "100")
		_, _ = io.WriteString(w, "dev1 is")
	})
	for address, expected := range map[string]string{
		silent:                              "502 Bad Gateway",
		brokenOff:                           "broke off",
		"http://127.0.0.1:1/":               "cannot reach",
		"http://made-up.invalid/the-secret": "cannot reach",
		"http://made-up.invalid:port/":      "not valid",
		"":                                  "cannot reach",
	} {
		said, err := call(t.Context(), access{"the-secret", address})
		if err == nil || !strings.Contains(err.Error(), expected) {
			t.Errorf("%s: got %q, %v", address, said, err)
			continue
		}
		for _, hidden := range []string{"made-up", "127.0.0.1", "the-secret"} {
			if strings.Contains(err.Error(), hidden) {
				t.Errorf("everybody could read %v", err)
			}
		}
	}
}

func TestALongAnswerIsCutOff(t *testing.T) {
	address := function(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = io.WriteString(w, strings.Repeat("a", 10*longestWords))
	})
	if said, err := call(t.Context(), access{"the-secret", address}); err != nil || len(said) != longestWords {
		t.Errorf("got %d letters, %v", len(said), err)
	}
}
