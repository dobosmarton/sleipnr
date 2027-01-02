// Package wire is how the Mac and a project's file account talk: one line of JSON, and behind some
// of them the bytes of a file. Both halves use it, so they can't understand it differently.
package wire

import (
	"bufio"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

const (
	// Greeting is the first line of the server. The Mac compares it letter by letter.
	Greeting = `{"sleipnr": "shared files"}`
	// LatestTime is in nanoseconds, in the year 2116. No file system has a problem with it.
	LatestTime = 1 << 62
	// Enough for the names and fingerprints of all files that a project may share.
	maxLineBytes = 4 << 20
)

// Request is what the Mac asks for. Behind a "put" come the bytes of the file.
type Request struct {
	Do     string `json:"do"`
	Folder string `json:"folder"`
	Name   string `json:"name"`
	// Expected is the fingerprint of what the Mac saw there, or nothing if there was no file.
	Expected *string `json:"expected"`
	Size     int64   `json:"size"`
	Modified int64   `json:"modified"`
}

// Looked answers "look". It has each project folder that is there.
type Looked struct {
	Folders map[string]Folder `json:"folders"`
}

// Folder is one project folder on the server. Another ID means that it is a new one.
type Folder struct {
	ID string `json:"id"`
	// What the server takes for shared.
	sharing.Folder
	sharing.Look
}

// Got answers "get". Behind it come the bytes of the file.
type Got struct {
	Size     int64 `json:"size"`
	Modified int64 `json:"modified"`
}

// Done answers "put" and "delete". It is false if the file changed since the Mac looked at it.
type Done struct {
	Done bool `json:"done"`
}

// NewReader has room for the longest line.
func NewReader(from io.Reader) *bufio.Reader { return bufio.NewReaderSize(from, maxLineBytes) }

// Send has no contents for most messages.
func Send(to io.Writer, message any, contents []byte) error {
	line, err := json.Marshal(message)
	if err != nil {
		return err
	}
	if _, err := to.Write(append(line, '\n')); err != nil || len(contents) == 0 {
		return err
	}
	_, err = to.Write(contents)
	return err
}

// ReceiveLine has io.EOF if the other side has left. The line is only good until the next one.
func ReceiveLine(from *bufio.Reader) ([]byte, error) {
	line, err := from.ReadSlice('\n')
	if errors.Is(err, io.EOF) && len(line) == 0 {
		return nil, io.EOF
	}
	if err != nil {
		return nil, fmt.Errorf("a message is too long, or broke off: %w", noEnd(err))
	}
	return line, nil
}

// ReceiveContents is for the bytes behind a line.
func ReceiveContents(from io.Reader, size int64) ([]byte, error) {
	contents := make([]byte, size)
	if _, err := io.ReadFull(from, contents); err != nil {
		return nil, fmt.Errorf("a file broke off: %w", noEnd(err))
	}
	return contents, nil
}

// noEnd is for an end in the middle of something, which is not how anybody leaves.
func noEnd(err error) error {
	if errors.Is(err, io.EOF) {
		return io.ErrUnexpectedEOF
	}
	return err
}
