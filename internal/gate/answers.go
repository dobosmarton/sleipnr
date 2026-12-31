package gate

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"time"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

// yesLasts is long enough to push again.
const yesLasts = 15 * time.Minute

// answers are the pushes that you said yes to. Each yes is for one push, and doesn't last long.
// It is an empty file whose name stands for the question.
type answers struct{ folder string }

func answersAbout(s *settings, repository string) answers {
	return answers{filepath.Join(s.State, "answers", repository)}
}

func (a answers) sayYes(q question) error {
	note, err := a.noteOf(q)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(a.folder, 0o700); err != nil {
		return err
	}
	if err := a.forgetOldOnes(); err != nil {
		return err
	}
	// The same yes again starts anew, because this also changes the time of an old note.
	return os.WriteFile(note, nil, 0o600)
}

func (a answers) isYes(q question) (bool, error) {
	note, err := a.noteOf(q)
	if err != nil {
		return false, err
	}
	details, err := os.Stat(note)
	if errors.Is(err, fs.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return !isOld(details), nil
}

func (a answers) forget(q question) error {
	note, err := a.noteOf(q)
	if err != nil {
		return err
	}
	return removeIfThere(note)
}

// noteOf has another name if anything else about the push is different, so its yes isn't found.
func (a answers) noteOf(q question) (string, error) {
	text, err := protocol.EncodeLine(q)
	if err != nil {
		return "", err
	}
	return filepath.Join(a.folder, fmt.Sprintf("%x", sha256.Sum256(text))), nil
}

func (a answers) forgetOldOnes() error {
	notes, err := os.ReadDir(a.folder)
	if err != nil {
		return err
	}
	for _, note := range notes {
		details, err := note.Info()
		if errors.Is(err, fs.ErrNotExist) {
			continue // another connection was faster
		}
		if err != nil {
			return err
		}
		if !isOld(details) {
			continue
		}
		if err := removeIfThere(filepath.Join(a.folder, note.Name())); err != nil {
			return err
		}
	}
	return nil
}

func isOld(note fs.FileInfo) bool { return time.Since(note.ModTime()) > yesLasts }

func removeIfThere(path string) error {
	if err := os.Remove(path); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	return nil
}
