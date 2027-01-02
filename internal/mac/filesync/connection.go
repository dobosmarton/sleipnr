package filesync

import (
	"bufio"
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
	"github.com/dobosmarton/sleipnr/internal/sharing"
	"github.com/dobosmarton/sleipnr/internal/wire"
)

const (
	answerWithin = time.Minute
	// A large file may take longer, but no connection should be slower than this.
	minBytesPerSecond = 250_000
	maxIDLength       = 64
)

// errBrokeOff is for everything that ends a connection, such as a server that goes to sleep.
var errBrokeOff = errors.New("the exchange of shared files broke off")

// An agent can write anything into an answer, so none of it may reach the message.
var errWrongAnswer = fmt.Errorf("%w: the server gave a wrong answer", errBrokeOff)

// Connection reaches the account of a project that can only exchange shared files. The other side is
// internal/exchange. It runs with the project's rights, so an agent can make it say anything: every
// answer is checked here before it is believed.
type Connection struct {
	requests io.Writer
	answers  *bufio.Reader
	// hangUp ends the waiting for an answer.
	hangUp func()
	// patience is how long an answer may take.
	patience time.Duration
}

// Connect never asks you anything, so it also works in the background. The connection is there for
// as long as do runs.
func Connect(ctx context.Context, device tailnet.Device, project string, do func(*Connection) error) (err error) {
	folder, err := os.MkdirTemp("", "sleipnr-")
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, os.RemoveAll(folder)) }() //nolint:forbidigo // no agent can reach it
	knownHosts := filepath.Join(folder, "known_hosts")
	if err := device.KnownHosts(knownHosts); err != nil {
		return err
	}
	ctx, hangUp := context.WithCancel(ctx)
	defer hangUp()
	ssh := device.SSH(ctx, knownHosts, config.FileAccount(project), "files")
	requests, err := ssh.StdinPipe()
	if err != nil {
		return err
	}
	answers, err := ssh.StdoutPipe()
	if err != nil {
		return err
	}
	if err := ssh.Start(); err != nil {
		return err
	}
	defer func() {
		hangUp()
		_ = ssh.Wait() // it was told to end, so how it did says nothing
	}()
	connection := &Connection{requests, wire.NewReader(answers), hangUp, answerWithin}
	if err := connection.greet(); err != nil {
		return err
	}
	return do(connection)
}

func (c *Connection) greet() error {
	return c.within(0, func() error {
		line, err := wire.ReceiveLine(c.answers)
		if err == nil && strings.TrimSpace(string(line)) != wire.Greeting {
			err = errWrongAnswer
		}
		return err
	})
}

func (c *Connection) look() (map[string]wire.Folder, error) {
	var answer wire.Looked
	err := c.ask(wire.Request{Do: "look"}, nil, &answer)
	if err == nil && answer.Folders == nil {
		err = errWrongAnswer
	}
	for _, folder := range answer.Folders {
		if err == nil && !isComplete(folder) {
			err = errWrongAnswer
		}
	}
	return answer.Folders, err
}

// isComplete is about what is missing or too much. What is in it is checked where it is used.
func isComplete(folder wire.Folder) bool {
	isThere := folder.ToServer != nil && folder.BothWays != nil && folder.Files != nil &&
		folder.Missing != nil && folder.Links != nil && folder.LeftOut != nil
	isShort := len(folder.Files) <= sharing.MaxFiles && len(folder.LeftOut) <= sharing.MaxFiles &&
		len(folder.Missing) <= sharing.MaxFiles && len(folder.Links) <= sharing.MaxFiles
	return isThere && isShort && len(folder.ID) <= maxIDLength
}

func (c *Connection) get(folder, name string) (file sharing.File, err error) {
	about := wire.Got{Size: -1, Modified: -1}
	if err := c.ask(wire.Request{Do: "get", Folder: folder, Name: name}, nil, &about); err != nil {
		return sharing.File{}, err
	}
	if about.Size < 0 || about.Size > sharing.MaxFileBytes || about.Modified < 0 || about.Modified > wire.LatestTime {
		return sharing.File{}, errWrongAnswer
	}
	err = c.within(about.Size, func() error {
		contents, err := wire.ReceiveContents(c.answers, about.Size)
		file = sharing.File{Contents: contents, Modified: about.Modified}
		return err
	})
	return file, err
}

// put is false if the file there changed since the look.
func (c *Connection) put(folder, name string, file sharing.File, expected *string) (isDone bool, err error) {
	var answer wire.Done
	err = c.ask(wire.Request{
		Do: "put", Folder: folder, Name: name, Expected: expected,
		Size: int64(len(file.Contents)), Modified: file.Modified,
	}, file.Contents, &answer)
	return answer.Done, err
}

// delete is as careful as put.
func (c *Connection) delete(folder, name string, expected *string) (isDone bool, err error) {
	var answer wire.Done
	err = c.ask(wire.Request{Do: "delete", Folder: folder, Name: name, Expected: expected}, nil, &answer)
	return answer.Done, err
}

func (c *Connection) ask(request wire.Request, contents []byte, answer any) error {
	return c.within(int64(len(contents)), func() error {
		if err := wire.Send(c.requests, request, contents); err != nil {
			return err
		}
		line, err := wire.ReceiveLine(c.answers)
		if err != nil {
			return err
		}
		if json.Unmarshal(line, answer) != nil {
			return errWrongAnswer
		}
		return nil
	})
}

// within ends the connection if the server takes too long. It could otherwise keep this Mac waiting
// forever.
func (c *Connection) within(size int64, do func() error) error {
	patience := c.patience + time.Duration(size)*time.Second/minBytesPerSecond
	tooLate := time.AfterFunc(patience, c.hangUp)
	err := do()
	isInTime := tooLate.Stop()
	switch {
	case err == nil:
		return nil
	case !isInTime:
		return fmt.Errorf("%w: the server took too long", errBrokeOff)
	case errors.Is(err, errBrokeOff):
		return err
	case errors.Is(err, io.EOF):
		return fmt.Errorf("%w: the server closed it", errBrokeOff)
	default:
		return fmt.Errorf("%w: %w", errBrokeOff, err)
	}
}
