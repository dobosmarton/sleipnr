package github

import (
	"context"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// PageSize is the most that GitHub puts on one page of a list.
const PageSize = 100

// API is GitHub's interface for programs, about one repository.
type API struct {
	Repository string
	address    string
	signIn     string
}

// NewAPI needs no key for a public repository.
func NewAPI(address, repository, key string) *API {
	signIn := ""
	if key != "" {
		signIn = forPrograms(key)
	}
	return &API{repository, fmt.Sprintf("%s/repos/%s", address, repository), signIn}
}

// Get reads what is at a path below the repository.
func (a *API) Get(ctx context.Context, path string, found any) error {
	return a.ask(ctx, http.MethodGet, path, nil, found)
}

// Send writes there, and reads what GitHub says about it.
func (a *API) Send(ctx context.Context, method, path string, content, found any) error {
	text, err := json.Marshal(content)
	if err != nil {
		return fmt.Errorf("this can't be sent to GitHub: %w", err)
	}
	return a.ask(ctx, method, path, text, found)
}

// Page is one page of a list. The first one has the number 1.
func Page[T any](ctx context.Context, a *API, path string, number int) ([]T, error) {
	var found []T
	err := a.Get(ctx, fmt.Sprintf("%s?per_page=%d&page=%d", path, PageSize, number), &found)
	return found, err
}

// All is the whole list.
func All[T any](ctx context.Context, a *API, path string) ([]T, error) {
	var all []T
	for number := 1; ; number++ {
		page, err := Page[T](ctx, a, path, number)
		if err != nil {
			return nil, err
		}
		all = append(all, page...)
		if len(page) < PageSize {
			return all, nil
		}
	}
}

func (a *API) ask(ctx context.Context, method, path string, content []byte, found any) error {
	said, err := ask(ctx, method, a.address+path, a.signIn, content)
	if err != nil {
		return err
	}
	if said.status == http.StatusUnauthorized {
		return ErrKeyRefused
	}
	if !said.isGood() {
		return saysNo(said)
	}
	if err := json.Unmarshal(said.text, found); err != nil {
		return noProperAnswer(err)
	}
	return nil
}

// saysNo passes on the explanation, such as that a pull request exists already.
func saysNo(said answer) error {
	reasons := []string{fmt.Sprintf("GitHub says no (%d).", said.status), messageIn(said.text)}
	var more struct {
		Errors []jsontext.Value `json:"errors"`
	}
	// Without more details, the first ones have to be enough.
	_ = json.Unmarshal(said.text, &more)
	for _, one := range more.Errors {
		reasons = append(reasons, messageIn(one))
	}
	reasons = slices.DeleteFunc(reasons, func(one string) bool { return one == "" })
	return protocol.RefusalError(strings.Join(reasons, " "))
}

// messageIn reads both forms that GitHub uses. Empty if it is another one.
func messageIn(detail []byte) string {
	var text string
	if json.Unmarshal(detail, &text) == nil {
		return text
	}
	var object struct {
		Message string `json:"message"`
	}
	if json.Unmarshal(detail, &object) == nil {
		return object.Message
	}
	return ""
}
