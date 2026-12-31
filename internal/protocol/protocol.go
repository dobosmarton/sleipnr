// Package protocol is what the two sides of the gatekeeper say to each other, so that they
// always agree on it.
//
// A connection starts with a [Request] in one line of JSON. If it asks for a service of Git,
// Git itself talks after that. If it is one of the wishes here, one answer follows.
package protocol

import (
	"bytes"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"fmt"
	"strings"
)

// Request is what every first line has. For a wish, the same line also has its details.
type Request struct {
	Do         Wish   `json:"do"`
	Repository string `json:"repository"`
}

// Wish is what an agent can ask for. Agents know these as the names of their tools.
type Wish string

// All of them.
const (
	ConfirmPush          Wish = "confirm_push"
	ListPullRequests     Wish = "list_pull_requests"
	ReadPullRequest      Wish = "read_pull_request"
	OpenPullRequest      Wish = "open_pull_request"
	ChangePullRequest    Wish = "change_pull_request"
	CommentOnPullRequest Wish = "comment_on_pull_request"
)

// RefusalError is a no of the gatekeeper. The agent reads it as it stands, so it is a whole
// sentence, and it never contains a key.
type RefusalError string

func (r RefusalError) Error() string { return string(r) }

// Refuse puts details into the sentence of a [RefusalError].
func Refuse(format string, details ...any) error {
	return RefusalError(fmt.Sprintf(format, details...))
}

// EncodeLine writes a value as one line of JSON. It is always the same for the same value.
func EncodeLine(value any) ([]byte, error) {
	line, err := json.Marshal(value, json.Deterministic(true))
	if err != nil {
		return nil, fmt.Errorf("this can't be written as JSON: %w", err)
	}
	return append(line, '\n'), nil
}

// Git's own form for an error: four digits for the length, then this and the reason.
const (
	errorMark    = "ERR "
	lengthDigits = 4
	mostBytes    = 65516
)

// EncodeRefusal writes a no. Git can read this too, and shows it to the agent.
func EncodeRefusal(reason string) []byte {
	text := errorMark + reason
	text = text[:min(len(text), mostBytes-1)] + "\n"
	return fmt.Appendf(nil, "%04x%s", len(text)+lengthDigits, text)
}

// DecodeAnswer reads the answer to a wish. If the gatekeeper said no, the error is its reason.
func DecodeAnswer(answer []byte) (jsontext.Value, error) {
	if len(answer) == 0 {
		return nil, RefusalError("The gatekeeper didn't answer.")
	}
	if len(answer) > lengthDigits {
		if reason, isRefusal := bytes.CutPrefix(answer[lengthDigits:], []byte(errorMark)); isRefusal {
			return nil, RefusalError(strings.TrimSpace(strings.ToValidUTF8(string(reason), "?")))
		}
	}
	result := jsontext.Value(bytes.TrimSpace(answer))
	if !result.IsValid() {
		return nil, RefusalError("The answer of the gatekeeper broke off.")
	}
	return result, nil
}
