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

var (
	// Words of a command for the security command are divided by spaces.
	oneWord = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)
	// How it shows the account of an item.
	accountLine = regexp.MustCompile(`"acct"<blob>="([^"]+)"`)
)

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

// Account is the one that this item belongs to. macOS doesn't ask you for that, only for the secret.
func (k Keychain) Account(ctx context.Context, item string) (account string, isThere bool, err error) {
	said, err := k.run(ctx, "", "find-generic-password", "-s", item)
	if isMissing(err) {
		return "", false, nil
	}
	if err != nil {
		return "", false, fmt.Errorf("the Keychain did not say whether it has %s: %w", item, err)
	}
	found := accountLine.FindStringSubmatch(said)
	if found == nil {
		return "", false, fmt.Errorf("the item %s in the Keychain has no account", item)
	}
	return found[1], true, nil
}

// Save replaces an older secret. Then it reads the new one back.
func (k Keychain) Save(ctx context.Context, item, account, secret string) error {
	if err := k.add(ctx, item, account, secret, ""); err != nil {
		return err
	}
	// With -i, the command ends well also if it could not save anything.
	if saved, _, err := k.Read(ctx, item, account); err != nil || saved != secret {
		return errors.Join(fmt.Errorf("the Keychain did not save %s for %s", item, account), err)
	}
	return nil
}

// SaveGuarded takes the place of every older one. macOS asks you before any program can read it, also
// before this one does.
func (k Keychain) SaveGuarded(ctx context.Context, item, account, secret string) error {
	if err := k.DeleteItem(ctx, item); err != nil {
		return err
	}
	if err := k.add(ctx, item, account, secret, ` -T ""`); err != nil {
		return err
	}
	// To read the secret back, you would have to allow it.
	if saved, _, err := k.Account(ctx, item); err != nil || saved != account {
		return errors.Join(fmt.Errorf("the Keychain did not save %s for %s", item, account), err)
	}
	return nil
}

func (k Keychain) add(ctx context.Context, item, account, secret, guard string) error {
	if !oneWord.MatchString(item) || !oneWord.MatchString(account) {
		return fmt.Errorf("%q and %q can't be names in the Keychain", item, account)
	}
	// It goes through the input, because other programs can see the words of a command.
	command := fmt.Sprintf("add-generic-password -U -s %s -a %s%s -X %s\n", item, account, guard, hex.EncodeToString([]byte(secret)))
	if _, err := k.run(ctx, command, "-i"); err != nil {
		return fmt.Errorf("the Keychain did not save %s for %s: %w", item, account, err)
	}
	return nil
}

// DeleteItem is for an item of which there is only one, whatever its account is. It may be gone
// already.
func (k Keychain) DeleteItem(ctx context.Context, item string) error {
	_, err := k.run(ctx, "", "delete-generic-password", "-s", item)
	if err == nil || isMissing(err) {
		return nil
	}
	return fmt.Errorf("the Keychain did not delete %s: %w", item, err)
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
