package sharing

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"strings"
	"syscall"
)

// This file makes sure that a name leads to the file that it means. An agent works in the same
// folders, and can put something else there at any time.

// ErrChanged is for a file that no look would have found like this. Somebody has changed it since
// then, so it is left alone until the next one.
var ErrChanged = errors.New("it changed since the last look")

// checkPlace has an error if the file doesn't belong there. No folder on the way may be a link to
// somewhere else.
func checkPlace(root *os.Root, name string) error {
	if !IsPlain(name) {
		return errors.New("a shared file has a name that isn't allowed")
	}
	isBehindLink, err := IsLinked(root, path.Dir(name))
	if err != nil {
		return err
	}
	if isBehindLink {
		return fmt.Errorf("%s is behind a link: %w", name, ErrChanged)
	}
	return nil
}

// IsLinked says whether this is a link, or one of the folders on the way is.
func IsLinked(root *os.Root, name string) (bool, error) {
	parts := strings.Split(name, "/")
	for count := range parts {
		details, err := root.Lstat(path.Join(parts[:count+1]...))
		if isNotThere(err) {
			return false, nil
		}
		if err != nil {
			return false, err
		}
		if details.Mode()&fs.ModeSymlink != 0 {
			return true, nil
		}
	}
	return false, nil
}

// isNotThere is also true if a folder on the way is a file.
func isNotThere(err error) bool {
	return errors.Is(err, fs.ErrNotExist) || errors.Is(err, syscall.ENOTDIR)
}

// openSame opens the ordinary file that was seen there, or has [ErrChanged]. What is there now
// could be a link to another file.
func openSame(root *os.Root, name string, seen fs.FileInfo) (*os.File, error) {
	// A pipe would make this wait forever without O_NONBLOCK. To files it means nothing.
	file, err := root.OpenFile(name, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	now, err := file.Stat()
	if err == nil && !os.SameFile(seen, now) {
		err = fmt.Errorf("%s: %w", name, ErrChanged)
	}
	if err != nil {
		return nil, errors.Join(err, file.Close())
	}
	return file, nil
}

// Fingerprint is the SHA-256 of the contents.
func Fingerprint(contents []byte) string {
	sum := sha256.Sum256(contents)
	return hex.EncodeToString(sum[:])
}

// fingerprint is that of a file, without having all of it in memory.
func fingerprint(root *os.Root, name string, seen fs.FileInfo) (_ string, err error) {
	file, err := openSame(root, name, seen)
	if err != nil {
		return "", err
	}
	defer func() { err = errors.Join(err, file.Close()) }()
	digest := sha256.New()
	if _, err := io.Copy(digest, file); err != nil {
		return "", err
	}
	return hex.EncodeToString(digest.Sum(nil)), nil
}
