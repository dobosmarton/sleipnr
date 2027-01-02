package tailscale

import (
	"context"
	"encoding/json/v2"
	"errors"
	"net/http"
	"regexp"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// The middle part is the ID of the token.
var accessToken = regexp.MustCompile(`^tskey-api-([A-Za-z0-9]+)-[A-Za-z0-9]+$`)

// lent is your access token. It can do everything that you can, so it is only kept in memory, and
// deleted at Tailscale as soon as the limited key is there.
type lent struct {
	access
	id string
}

func lend(address, token string) (*lent, error) {
	found := accessToken.FindStringSubmatch(token)
	if found == nil {
		return nil, errors.New("that is not an access token. It starts with tskey-api-")
	}
	return &lent{access{address, token, rights}, found[1]}, nil
}

// giveBack deletes it. A token that Tailscale doesn't know is gone already.
func (l *lent) giveBack(ctx context.Context) error {
	if err := l.deleteKey(ctx, l.id); !errors.Is(err, errKeyRefused) {
		return err
	}
	return nil
}

func (l *lent) deleteKey(ctx context.Context, id string) error {
	_, err := l.call(ctx, http.MethodDelete, keysOf+"/"+id, nil)
	return err
}

// --- The tag ---

// The key is tied to the tag, so that must be there first.
func (l *lent) hasTag(ctx context.Context) (bool, error) {
	now, err := l.read(ctx)
	if err != nil {
		return false, err
	}
	_, hasTag := tagOwners(now.policy)[tailnet.ServerTag]
	return hasTag, nil
}

// addTag opens nothing, and leaves all other rules as they are.
func (l *lent) addTag(ctx context.Context, owner string) error {
	now, err := l.read(ctx)
	if err != nil {
		return err
	}
	policy, areRules := now.policy.(map[string]any)
	if !areRules || now.version == "" {
		return errors.New("tailscale sent no rules, so nothing was changed")
	}
	owners := tagOwners(policy)
	if owners == nil {
		owners = map[string]any{}
	}
	owners[tailnet.ServerTag] = []string{owner}
	policy["tagOwners"] = owners
	_, err = l.callFor(ctx, http.MethodPost, rulesOf, policy, now.version)
	return err
}

func tagOwners(policy any) map[string]any {
	rules, _ := policy.(map[string]any)
	owners, _ := rules["tagOwners"].(map[string]any)
	return owners
}

// --- The limited key ---

type newKey struct {
	ID     string `json:"id"`
	Secret string `json:"key"`
}

// makeKey puts a limited key into the Keychain. If that fails, the key is deleted at Tailscale.
func (l *lent) makeKey(ctx context.Context, into keychain.Keychain, item, description string) (newKey, error) {
	said, err := l.call(ctx, http.MethodPost, keysOf, map[string]any{
		"keyType":     "client",
		"description": description,
		// Tailscale wants the last one together with policy_file.
		"scopes": slices.Concat(rights, []string{"devices:posture_attributes"}),
		"tags":   []string{tailnet.ServerTag},
	})
	if err != nil {
		return newKey{}, err
	}
	// Tailscale shows the secret only in this one answer.
	var key newKey
	if json.Unmarshal(said.text, &key) != nil || key.ID == "" || key.Secret == "" {
		return newKey{}, unreadable("new key")
	}
	if err := into.SaveGuarded(ctx, item, key.ID, key.Secret); err != nil {
		return newKey{}, errors.Join(err, l.deleteKey(ctx, key.ID))
	}
	return key, nil
}

// deleteOlder is about your keys with the same description, from earlier runs. It says whether there
// were any.
func (l *lent) deleteOlder(ctx context.Context, than newKey, description string) (bool, error) {
	// With your access token, these are only the keys that you own.
	listed, err := ask[struct {
		Keys []struct {
			ID          string `json:"id"`
			Kind        string `json:"keyType"`
			Description string `json:"description"`
		} `json:"keys"`
	}](ctx, l.access, keysOf, "keys")
	if err != nil {
		return false, err
	}
	wereThere := false
	for _, one := range listed.Keys {
		if one.Kind != "client" || one.Description != description || one.ID == than.ID {
			continue
		}
		if err := l.deleteKey(ctx, one.ID); err != nil {
			return false, err
		}
		wereThere = true
	}
	return wereThere, nil
}
