// Package tailscale reads and changes what one tailnet allows, through Tailscale's interface for
// programs. It holds the key for that, and the token that the key buys.
package tailscale

import (
	"bytes"
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"slices"
	"strings"
	"time"
)

const (
	// Host is the only one that gets the key.
	Host         = "https://api.tailscale.com"
	answerWithin = 30 * time.Second

	jsonContent = "application/json"
	formContent = "application/x-www-form-urlencoded"
)

var (
	errKeyRefused = errors.New("tailscale no longer accepts this key")
	// The key works, but not for this.
	errNotAllowed = errors.New("the Tailscale key lacks a right")
	errChanged    = errors.New("the rules changed since they were read, so run plan again")
)

var client = &http.Client{
	Timeout: answerWithin,
	// Only Tailscale may get the key.
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

type answer struct {
	text []byte
	// The version of the rules, if it is about them.
	version string
}

// access is what a key or a token lets this program do.
type access struct {
	address, token string
	rights         []string
}

// call sends the body as JSON. With nil, it sends none.
func (a access) call(ctx context.Context, method, resource string, body any) (answer, error) {
	return a.callFor(ctx, method, resource, body, "")
}

// callFor is refused if the rules have another version by now. Empty stands for any.
func (a access) callFor(ctx context.Context, method, resource string, body any, version string) (answer, error) {
	var content []byte
	if body != nil {
		var err error
		if content, err = json.Marshal(body, json.Deterministic(true)); err != nil {
			return answer{}, err
		}
	}
	request, err := newRequest(ctx, method, a.address, resource, content)
	if err != nil {
		return answer{}, err
	}
	request.Header.Set("Accept", jsonContent)
	request.Header.Set("Authorization", "Bearer "+a.token)
	if body != nil {
		request.Header.Set("Content-Type", jsonContent)
	}
	if version != "" {
		request.Header.Set("If-Match", version)
	}
	return send(request)
}

// need looks first, because Tailscale answers "not found" when a right is missing.
func (a access) need(right string) error {
	if slices.Contains(a.rights, right) {
		return nil
	}
	return fmt.Errorf("%w: %s", errNotAllowed, right)
}

// buyToken gives the key for a token that works for an hour.
func buyToken(ctx context.Context, address, id, secret string) (access, error) {
	form := url.Values{"client_id": {id}, "client_secret": {secret}}.Encode()
	request, err := newRequest(ctx, http.MethodPost, address, "oauth/token", []byte(form))
	if err != nil {
		return access{}, err
	}
	request.Header.Set("Content-Type", formContent)
	said, err := send(request)
	if err != nil {
		return access{}, err
	}
	bought, err := parse[struct {
		Token  string `json:"access_token"`
		Rights string `json:"scope"`
	}](said, "tokens")
	if err == nil && bought.Token == "" {
		err = unreadable("tokens")
	}
	return access{address, bought.Token, strings.Fields(bought.Rights)}, err
}

func newRequest(ctx context.Context, method, address, resource string, content []byte) (*http.Request, error) {
	return http.NewRequestWithContext(ctx, method, address+"/api/v2/"+resource, bytes.NewReader(content))
}

func send(request *http.Request) (answer, error) {
	response, err := client.Do(request)
	if err != nil {
		return answer{}, fmt.Errorf("cannot reach Tailscale: %w", err)
	}
	text, err := io.ReadAll(response.Body)
	if err := errors.Join(err, response.Body.Close()); err != nil {
		return answer{}, fmt.Errorf("the answer from Tailscale broke off: %w", err)
	}
	what := request.Method + " " + request.URL.Path
	switch response.StatusCode {
	case http.StatusOK:
		return answer{text, response.Header.Get("ETag")}, nil
	case http.StatusPreconditionFailed:
		return answer{}, errChanged
	case http.StatusUnauthorized:
		return answer{}, errKeyRefused
	case http.StatusForbidden:
		return answer{}, fmt.Errorf("%w: %s", errNotAllowed, what)
	default:
		return answer{}, fmt.Errorf("tailscale refused %s (%d): %s", what, response.StatusCode, text)
	}
}

// parse leaves out the reason if it fails, because the answer may hold a key.
func parse[T any](said answer, what string) (found T, err error) {
	if json.Unmarshal(said.text, &found) != nil {
		return *new(T), unreadable(what)
	}
	return found, nil
}

func unreadable(what string) error {
	return fmt.Errorf("tailscale sent an unreadable answer about its %s", what)
}
