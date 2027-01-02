package wake

import (
	"bytes"
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	// The function itself may take 70 seconds, if the server is just going to sleep.
	answerWithin  = 80 * time.Second
	longestAnswer = 4 << 10
)

// Only this address may get the secret, so it follows no other one.
var client = &http.Client{
	Timeout:       answerWithin,
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

// call has what the function says.
func call(ctx context.Context, access access) (string, error) {
	body, err := json.Marshal(map[string]string{"secret": access.Secret, "from": "Mac"})
	if err != nil {
		return "", errors.New("this secret can't be sent")
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, access.Address, bytes.NewReader(body))
	if err != nil {
		return "", errors.New("the address of the wake function is not valid")
	}
	request.Header.Set("Content-Type", "application/json")
	answer, err := client.Do(request)
	if err != nil {
		return "", fmt.Errorf("cannot reach the wake function: %s", withoutAddress(err, request.URL))
	}
	defer func() { _ = answer.Body.Close() }()
	said, err := io.ReadAll(io.LimitReader(answer.Body, longestAnswer))
	if err != nil {
		return "", fmt.Errorf("the wake function broke off: %s", withoutAddress(err, request.URL))
	}
	if answer.StatusCode == http.StatusOK {
		return string(said), nil
	}
	if len(said) == 0 {
		return "", errors.New("the wake function says " + answer.Status)
	}
	return "", errors.New(string(said))
}

// withoutAddress is because a message lands in a log, and people show others what went wrong.
func withoutAddress(err error, address *url.URL) string {
	if problem, isOne := errors.AsType[*url.Error](err); isOne {
		err = problem.Err
	}
	return strings.ReplaceAll(err.Error(), address.Hostname(), "its address")
}
