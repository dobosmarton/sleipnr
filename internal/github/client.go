// Package github asks GitHub about a repository, and writes there.
//
// Only our own code decides what is asked. Nothing that a project sends becomes part of an
// address without a check.
package github

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"time"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

const (
	timeout       = 30 * time.Second
	mostRedirects = 10
	// Such as "2027-03-30 09:12:11 UTC".
	expiresHeader = "GitHub-Authentication-Token-Expiration"
	signInHeader  = "Authorization"
)

// ErrKeyRefused happens to everyone at some point, because limited keys expire.
const ErrKeyRefused = protocol.RefusalError("GitHub doesn't accept the key for this repository any more. " +
	"The person you work for has to replace it.")

var client = &http.Client{Timeout: timeout, CheckRedirect: followWithoutKey}

type answer struct {
	status  int
	expires string
	text    []byte
}

func (a answer) isGood() bool { return a.status >= 200 && a.status < 300 }

// followWithoutKey keeps the key at the address that it is for. A change isn't sent on at all.
func followWithoutKey(next *http.Request, before []*http.Request) error {
	if before[0].Method != http.MethodGet {
		return http.ErrUseLastResponse
	}
	if len(before) >= mostRedirects {
		return errors.New("it only sends us somewhere else")
	}
	next.Header.Del(signInHeader)
	return nil
}

func ask(ctx context.Context, method, address, signIn string, content []byte) (answer, error) {
	request, err := http.NewRequestWithContext(ctx, method, address, bytes.NewReader(content))
	if err != nil {
		return answer{}, noProperAnswer(err)
	}
	request.Header.Set("Accept", "application/vnd.github+json")
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("X-GitHub-Api-Version", "2026-03-10")
	if signIn != "" {
		request.Header.Set(signInHeader, signIn)
	}
	response, err := client.Do(request)
	if err != nil {
		return answer{}, noProperAnswer(err)
	}
	text, err := io.ReadAll(response.Body)
	if err := errors.Join(err, response.Body.Close()); err != nil {
		return answer{}, noProperAnswer(err)
	}
	return answer{response.StatusCode, response.Header.Get(expiresHeader), text}, nil
}

func noProperAnswer(reason any) error {
	return protocol.Refuse("GitHub gives no proper answer: %v", reason)
}
