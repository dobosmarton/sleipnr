package sharing

import (
	"crypto/rand"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"syscall"
	"time"
)

const (
	draftStart = ".sleipnr-draft-"
	// Nobody but the owner may read a new file, and nothing that arrives can be started.
	newFile        = 0o600
	newFolder      = 0o700
	withoutExecute = 0o666
)

// File is one shared file.
type File struct {
	Contents []byte
	// Modified is when its contents last changed, in nanoseconds since 1970. Programs judge the age
	// of data by it.
	Modified int64
}

// Read has an empty file without a date if there is none. It has [ErrChanged] if the file is larger
// than that.
func Read(root *os.Root, name string, most int64) (_ File, err error) {
	if err := checkPlace(root, name); err != nil {
		return File{}, err
	}
	seen, err := root.Lstat(name)
	if isNotThere(err) || err == nil && !seen.Mode().IsRegular() {
		return File{}, nil
	}
	if err != nil {
		return File{}, err
	}
	file, err := openSame(root, name, seen)
	if err != nil {
		return File{}, err
	}
	defer func() { err = errors.Join(err, file.Close()) }()
	contents, err := io.ReadAll(io.LimitReader(file, most+1))
	if err != nil {
		return File{}, err
	}
	if int64(len(contents)) > most {
		return File{}, fmt.Errorf("%s is too large: %w", name, ErrChanged)
	}
	return File{contents, seen.ModTime().UnixNano()}, nil
}

// Write replaces the file, unless somebody changed it since the last look. What it expects
// is the fingerprint from then, or nil if there was no file. It says whether it did it.
func Write(root *os.Root, name string, file File, expected *string) (isDone bool, err error) {
	if isSame, err := stillHas(root, name, expected); err != nil || !isSame {
		return false, err
	}
	mode, err := modeOf(root, name)
	if err != nil {
		return false, err
	}
	if err := root.MkdirAll(path.Dir(name), newFolder); err != nil {
		return false, err
	}
	return replace(root, name, file, mode, expected)
}

func modeOf(root *os.Root, name string) (fs.FileMode, error) {
	details, err := root.Lstat(name)
	if errors.Is(err, fs.ErrNotExist) {
		return newFile, nil
	}
	if err != nil {
		return 0, err
	}
	return details.Mode() & withoutExecute, nil
}

// replace does it in one step, so nobody ever reads half of a file. It looks once more right before
// that, because somebody could have saved the file while the draft was written.
func replace(root *os.Root, name string, file File, mode fs.FileMode, expected *string) (isDone bool, err error) {
	draft := path.Join(path.Dir(name), draftStart+rand.Text())
	defer func() {
		// It is only still there if something went wrong.
		if problem := root.Remove(draft); !errors.Is(problem, fs.ErrNotExist) {
			err = errors.Join(err, problem)
		}
	}()
	if err := writeDraft(root, draft, file, mode); err != nil {
		return false, err
	}
	if isSame, err := stillHas(root, name, expected); err != nil || !isSame {
		return false, err
	}
	if err := root.Rename(draft, name); err != nil {
		return false, err
	}
	return true, nil
}

func writeDraft(root *os.Root, draft string, contents File, mode fs.FileMode) error {
	file, err := root.OpenFile(draft, os.O_CREATE|os.O_EXCL|os.O_WRONLY, newFile)
	if err != nil {
		return err
	}
	_, writeErr := file.Write(contents.Contents)
	// After a power cut, there could otherwise be an empty file, which then goes to the other side.
	if err := errors.Join(writeErr, file.Chmod(mode), file.Sync(), file.Close()); err != nil {
		return err
	}
	modified := time.Unix(0, contents.Modified)
	return root.Chtimes(draft, modified, modified)
}

// Delete is as careful as [Write].
func Delete(root *os.Root, name string, expected *string) (isDone bool, err error) {
	if isSame, err := stillHas(root, name, expected); err != nil || !isSame {
		return false, err
	}
	if err := root.Remove(name); err != nil && !isNotThere(err) {
		return false, err
	}
	return true, nil
}

// stillHas is also false if something else than a file is in its place now, or in that of a folder
// on the way.
func stillHas(root *os.Root, name string, expected *string) (bool, error) {
	if err := checkPlace(root, name); err != nil {
		return false, onlyProblems(err)
	}
	details, err := root.Lstat(name)
	switch {
	case errors.Is(err, fs.ErrNotExist):
		return expected == nil, nil
	case errors.Is(err, syscall.ENOTDIR):
		return false, nil
	case err != nil:
		return false, err
	case expected == nil || !details.Mode().IsRegular():
		return false, nil
	}
	now, err := fingerprint(root, name, details)
	return err == nil && now == *expected, onlyProblems(err)
}

// onlyProblems leaves out [ErrChanged]. One file that changed must not stop the sync of all others.
func onlyProblems(err error) error {
	if errors.Is(err, ErrChanged) {
		return nil
	}
	return err
}
