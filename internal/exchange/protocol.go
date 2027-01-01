package exchange

import (
	"bufio"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// Each side sends one line of JSON, and behind some of them the bytes of a file. The other side is
// infra/lib/file_account.py.

const (
	// The Mac compares it letter by letter.
	greeting = `{"sleipnr": "shared files"}`
	// Enough for the names and fingerprints of all files that a project may share.
	maxLineBytes = 4 << 20
)

type request struct {
	Do     string `json:"do"`
	Folder string `json:"folder"`
	Name   string `json:"name"`
	// Expected is the fingerprint of what the Mac saw there, or nothing if there was no file.
	Expected *string `json:"expected"`
	Size     int64   `json:"size"`
	Modified int64   `json:"modified"`
}

// answer has the line, and the bytes behind it.
type answer struct {
	about    any
	contents []byte
}

type looked struct {
	Folders map[string]folder `json:"folders"`
}

// folder is one project folder. Another ID means that it is a new one.
type folder struct {
	ID string `json:"id"`
	sharing.Folder
	sharing.Look
}

type got struct {
	Size     int   `json:"size"`
	Modified int64 `json:"modified"`
}

// done is false if the file changed since the Mac looked at it.
type done struct {
	Done bool `json:"done"`
}

// receive has io.EOF if the Mac has left.
func receive(mac *bufio.Reader) (request, error) {
	line, err := mac.ReadSlice('\n')
	if errors.Is(err, io.EOF) && len(line) == 0 {
		return request{}, io.EOF
	}
	if err != nil {
		return request{}, fmt.Errorf("a message is too long, or broke off: %w", noEnd(err))
	}
	// A number that the Mac leaves out is not allowed.
	received := request{Size: -1, Modified: -1}
	err = json.Unmarshal(line, &received)
	return received, err
}

func receiveContents(mac io.Reader, size int64) ([]byte, error) {
	contents := make([]byte, size)
	if _, err := io.ReadFull(mac, contents); err != nil {
		return nil, fmt.Errorf("a file broke off: %w", noEnd(err))
	}
	return contents, nil
}

// noEnd is for an end in the middle of something, which is not how the Mac leaves.
func noEnd(err error) error {
	if errors.Is(err, io.EOF) {
		return io.ErrUnexpectedEOF
	}
	return err
}

func (a answer) send(to io.Writer) error {
	line, err := json.Marshal(a.about)
	if err != nil {
		return err
	}
	if _, err := to.Write(append(line, '\n')); err != nil {
		return err
	}
	_, err = to.Write(a.contents)
	return err
}
