// Package keychain keeps secrets in the Keychain of macOS, through Apple's own security command.
package keychain

import (
	"bytes"
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"os/exec"
	"regexp"
	"strings"
)

// Keychain is the one that this security command opens.
type Keychain struct{ Security string }

// OfMacOS is your own.
var OfMacOS = Keychain{"/usr/bin/security"}

// How the security command ends if there is no such item.
const notFound = 44

// Words of a command for the security command are divided by spaces.
var oneWord = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)

// Read has false if there is no such item. If you refuse, or the Keychain is locked, that is a
// problem: whoever asks could otherwise think that the secret is gone, and make another one.
func (k Keychain) Read(ctx context.Context, item, account string) (secret string, isThere bool, err error) {
	said, err := k.run(ctx, "", "find-generic-password", "-s", item, "-a", account, "-w")
	if isMissing(err) {
		return "", false, nil
	}
	if err != nil {
		return "", false, fmt.Errorf("the Keychain did not open %s for %s: %w", item, account, err)
	}
	return strings.TrimSuffix(said, "\n"), true, nil
}

// Save replaces an older secret. Then it reads the new one back.
func (k Keychain) Save(ctx context.Context, item, account, secret string) error {
	if !oneWord.MatchString(item) || !oneWord.MatchString(account) {
		return fmt.Errorf("%q and %q can't be names in the Keychain", item, account)
	}
	// It goes through the input, because other programs can see the words of a command.
	command := fmt.Sprintf("add-generic-password -U -s %s -a %s -X %s\n", item, account, hex.EncodeToString([]byte(secret)))
	if _, err := k.run(ctx, command, "-i"); err != nil {
		return fmt.Errorf("the Keychain did not save %s for %s: %w", item, account, err)
	}
	// With -i, the command ends well also if it could not save anything.
	if saved, _, err := k.Read(ctx, item, account); err != nil || saved != secret {
		return errors.Join(fmt.Errorf("the Keychain did not save %s for %s", item, account), err)
	}
	return nil
}

// Delete is for an item that may be gone already.
func (k Keychain) Delete(ctx context.Context, item, account string) error {
	_, err := k.run(ctx, "", "delete-generic-password", "-s", item, "-a", account)
	if err == nil || isMissing(err) {
		return nil
	}
	return fmt.Errorf("the Keychain did not delete %s for %s: %w", item, account, err)
}

func isMissing(err error) bool {
	failed, hasEnded := errors.AsType[*exec.ExitError](err)
	return hasEnded && failed.ExitCode() == notFound
}

func (k Keychain) run(ctx context.Context, input string, arguments ...string) (string, error) {
	security := exec.CommandContext(ctx, k.Security, arguments...) //nolint:gosec // it is Apple's, or one of a test
	security.Stdin = strings.NewReader(input)
	var said bytes.Buffer
	security.Stdout = &said
	err := security.Run()
	return said.String(), err
}
