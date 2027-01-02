// Package wake wakes a paused server when you open Rex, without a sign-in to AWS.
//
// A small function in AWS can start this one server, and nothing else. It does so for whoever knows the
// secret, which is made here. The Keychain keeps it, and AWS only gets its hash.
package wake

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"github.com/dobosmarton/sleipnr/infra/aws"
	"github.com/dobosmarton/sleipnr/internal/mac/background"
	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
	"github.com/dobosmarton/sleipnr/internal/mac/stacks"
)

const (
	rex     = "com.superlogical.rex"
	applied = "Applied. Next, run watch for this Mac and phone for your iPhone."
	tapNow  = "Now tap " + shortcutName + " on your iPhone. " + oldListHint
)

// It runs a command each time Rex comes to the front.
//
//go:embed rex_opened.js
var rexOpened string

// Mac is what this needs of your Mac. A test has its own.
type Mac struct {
	Keychain  keychain.Keychain
	Programs  background.Programs
	PhoneList PhoneList
	Shortcuts Shortcuts
	SignedIn  func(profile, region string) stacks.Ask
	// Self is this program, which the background starts.
	Self string
}

// This is the real one.
func This() (Mac, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return Mac{}, err
	}
	self, err := os.Executable()
	return Mac{keychain.OfMacOS, background.Of(home), PhoneListOf(home), OfMacOS, stacks.SignedIn, self}, err
}

// Waker is for one server.
type Waker struct {
	server config.Server
	// The way to its config.
	path string
	mac  Mac
	aws  stacks.Account
	says io.Writer
}

// For reads the config of the server. Says hears what you should know.
func For(files config.Files, mac Mac, says io.Writer) (Waker, error) {
	server, err := files.Server()
	if err != nil {
		return Waker{}, err
	}
	path, err := filepath.Abs(files.Path())
	// Your full sign-in, because the stack creates a role.
	ask := mac.SignedIn(server.AdminProfile, server.Region)
	return Waker{server, path, mac, stacks.Account{Ask: ask, Says: says}, says}, err
}

func (w Waker) say(line string) error {
	_, err := fmt.Fprintln(w.says, line)
	return err
}

// --- AWS ---

func (w Waker) stack() string { return "wake-" + w.server.Name }

// template is the same as in AWS only with the secret that AWS has the hash of.
func (w Waker) template(ctx context.Context, secret string) (stacks.Template, error) {
	server, err := w.aws.Existing(ctx, w.server.Stack())
	if err != nil {
		return stacks.Template{}, err
	}
	instance, err := server.Output("InstanceId")
	if err != nil {
		return stacks.Template{}, err
	}
	hash := sha256.Sum256([]byte(secret))
	return stacks.Template{
		Stack: w.stack(),
		Text:  aws.WakeTemplate,
		Values: []stacks.Value{
			{Name: "Name", Text: w.server.Name},
			{Name: "InstanceId", Text: instance},
			{Name: "SecretHash", Text: hex.EncodeToString(hash[:])},
			{Name: "Code", Text: aws.WakeFunction},
		},
		Server:  w.server.Name,
		Options: []string{"--capabilities", "CAPABILITY_NAMED_IAM"},
	}, nil
}

// Plan says what AWS would change, and changes nothing. Without a secret yet, it compares the hash of
// an empty one, because only apply makes one.
func (w Waker) Plan(ctx context.Context) error {
	access, _, err := w.findAccess(ctx)
	if err != nil {
		return err
	}
	template, err := w.template(ctx, access.Secret)
	if err != nil {
		return err
	}
	changes, err := w.aws.Plan(ctx, template)
	if err != nil {
		return err
	}
	return w.say(stacks.Describe(changes))
}

// Apply creates or updates the function in AWS.
func (w Waker) Apply(ctx context.Context) error {
	access, isThere, err := w.findAccess(ctx)
	if err != nil {
		return err
	}
	if !isThere {
		access = newAccess()
	}
	return w.deploy(ctx, access)
}

// Renew does the same with a new secret. The old one stops working.
func (w Waker) Renew(ctx context.Context) error { return w.deploy(ctx, newAccess()) }

func (w Waker) deploy(ctx context.Context, access access) error {
	template, err := w.template(ctx, access.Secret)
	if err != nil {
		return err
	}
	// Saved first, so that AWS never has the hash of a secret that got lost.
	if err := w.saveAccess(ctx, access); err != nil {
		return err
	}
	if err := w.aws.Deploy(ctx, template); err != nil {
		return err
	}
	stack, err := w.aws.Existing(ctx, template.Stack)
	if err != nil {
		return err
	}
	if access.Address, err = stack.Output("Address"); err != nil {
		return err
	}
	if err := errors.Join(w.saveAccess(ctx, access), w.updatePhone(access)); err != nil {
		return err
	}
	return w.say(applied)
}

// updatePhone is because the iPhone needs a new secret too. Only if it wakes this server.
func (w Waker) updatePhone(access access) error {
	isListed, err := w.mac.PhoneList.has(w.server.Name)
	if err != nil || !isListed {
		return err
	}
	if err := w.mac.PhoneList.save(w.server.Name, access); err != nil {
		return err
	}
	return w.say(tapNow)
}

// --- The iPhone and this Mac ---

// Phone gives your iPhone the list, and the shortcut if that is missing. iCloud brings both.
func (w Waker) Phone(ctx context.Context) error {
	access, err := w.readyAccess(ctx)
	if err != nil {
		return err
	}
	if err := w.mac.PhoneList.save(w.server.Name, access); err != nil {
		return err
	}
	hasShortcut, err := w.mac.Shortcuts.has(ctx)
	if err != nil {
		return err
	}
	if hasShortcut {
		return w.say(tapNow)
	}
	if err := w.mac.Shortcuts.offer(ctx, w.says); err != nil {
		return err
	}
	return w.say("Click Add Shortcut in the Shortcuts app.")
}

// Watch wakes the server from now on when Rex opens on this Mac.
func (w Waker) Watch(ctx context.Context) error {
	if _, err := w.readyAccess(ctx); err != nil {
		return err
	}
	if err := w.mac.Programs.Install(ctx, w.watcher()); err != nil {
		return err
	}
	return w.say("From now on, opening Rex on this Mac wakes " + w.server.Name + ".")
}

// Unwatch stops that.
func (w Waker) Unwatch(ctx context.Context) error {
	if err := w.mac.Programs.Remove(ctx, w.watcher().Label); err != nil {
		return err
	}
	return w.say("Opening Rex on this Mac no longer wakes " + w.server.Name + ".")
}

func (w Waker) watcher() background.Program {
	return background.Program{
		Label: "sleipnr.wake-" + w.server.Name,
		Command: []string{
			"/usr/bin/osascript", "-l", "JavaScript", "-e", rexOpened, rex,
			w.mac.Self, "wake", "now", w.path,
		},
		Log: "sleipnr-wake.log",
	}
}

// Now wakes the server.
func (w Waker) Now(ctx context.Context) error {
	access, err := w.readyAccess(ctx)
	if err != nil {
		return err
	}
	answer, err := call(ctx, access)
	if err != nil {
		return err
	}
	return w.say(answer)
}
