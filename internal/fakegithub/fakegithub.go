// Package fakegithub stands in for GitHub in tests. No test reaches the real one.
package fakegithub

import (
	"encoding/json/v2"
	"io"
	"net/http"
	"net/http/httptest"
	"slices"
	"strconv"
	"strings"
	"sync"
	"testing"
)

const usualPageSize = 30

// Site knows only the answers that a test gives it. To everything else it says "not found".
type Site struct {
	Address string

	lock    sync.Mutex
	answers map[string]any
	asked   []Asked
}

// Asked is a question that arrived.
type Asked struct {
	// Such as "GET /repos/me/app".
	Question string
	SignIn   string
	Content  map[string]any
}

// Answer is for the cases in which contents alone are not enough.
type Answer struct {
	Status   int
	Content  any
	Location string
	Expires  string
}

// Start runs until the end of the test.
func Start(t *testing.T) *Site {
	t.Helper()
	site := &Site{answers: map[string]any{}}
	server := httptest.NewServer(http.HandlerFunc(site.answer))
	t.Cleanup(server.Close)
	site.Address = server.URL
	return site
}

// Set gives the answer to a question: an Answer, contents, or a function that gets what was sent
// and returns one of these. Contents in a string are sent as they are, and all others as JSON.
func (s *Site) Set(question string, answer any) {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.answers[question] = answer
}

// OpenRepository lets every key change this repository. It is made up, like all keys in tests.
func (s *Site) OpenRepository(name string) {
	s.Set("GET /user", Answer{Content: map[string]any{"login": "me"}, Expires: "2027-03-30 09:12:11 UTC"})
	s.Set("GET /repos/"+name, map[string]any{})
	s.Set("GET /"+name+".git/info/refs", "refs")
}

// Asked has all questions so far.
func (s *Site) Asked() []Asked {
	s.lock.Lock()
	defer s.lock.Unlock()
	return slices.Clone(s.asked)
}

// Written has those that change something.
func (s *Site) Written() []Asked {
	return slices.DeleteFunc(s.Asked(), func(one Asked) bool { return strings.HasPrefix(one.Question, "GET ") })
}

func (s *Site) answer(response http.ResponseWriter, request *http.Request) {
	sent, err := io.ReadAll(request.Body)
	if err != nil {
		http.Error(response, err.Error(), http.StatusBadRequest)
		return
	}
	one := Asked{Question: request.Method + " " + request.URL.Path, SignIn: request.Header.Get("Authorization")}
	if len(sent) > 0 {
		if err := json.Unmarshal(sent, &one.Content); err != nil {
			http.Error(response, err.Error(), http.StatusBadRequest)
			return
		}
	}
	found := s.find(one)
	if found.Location != "" {
		response.Header().Set("Location", found.Location)
	}
	if found.Expires != "" {
		response.Header().Set("GitHub-Authentication-Token-Expiration", found.Expires)
	}
	if found.Status != 0 {
		response.WriteHeader(found.Status)
	}
	_, _ = response.Write(asSent(found.Content, request))
}

func (s *Site) find(one Asked) Answer {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.asked = append(s.asked, one)
	found, isKnown := s.answers[one.Question]
	if !isKnown {
		return Answer{Status: http.StatusNotFound, Content: map[string]any{"message": "Not Found"}}
	}
	if decide, isFunction := found.(func(map[string]any) any); isFunction {
		found = decide(one.Content)
	}
	if answer, isWhole := found.(Answer); isWhole {
		return answer
	}
	return Answer{Content: found}
}

// asSent gives out lists in pages, as GitHub does.
func asSent(content any, request *http.Request) []byte {
	if text, isText := content.(string); isText {
		return []byte(text)
	}
	if list, isList := content.([]any); isList {
		size := numberIn(request, "per_page", usualPageSize)
		start := min((numberIn(request, "page", 1)-1)*size, len(list))
		content = list[start:min(start+size, len(list))]
	}
	text, err := json.Marshal(content)
	if err != nil {
		panic(err) // a mistake in the test
	}
	return text
}

func numberIn(request *http.Request, name string, usual int) int {
	number, err := strconv.Atoi(request.URL.Query().Get(name))
	if err != nil {
		return usual
	}
	return number
}
