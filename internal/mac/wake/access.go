package wake

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/json/v2"
	"errors"
	"fmt"
)

const (
	// The name of the item in the Keychain. There is one for each server.
	item        = "sleipnr-wake"
	secretBytes = 32
)

// access is what it takes to wake a server. The Keychain holds it as JSON.
type access struct {
	Secret string `json:"secret"`
	// Address is empty until AWS has the function.
	Address string `json:"address"`
}

func (a access) canCall() bool { return a.Address != "" }

func newAccess() access {
	secret := make([]byte, secretBytes)
	_, _ = rand.Read(secret) // it never fails, it would end the program
	return access{Secret: base64.RawURLEncoding.EncodeToString(secret)}
}

func (w Waker) findAccess(ctx context.Context) (found access, isThere bool, err error) {
	text, isThere, err := w.mac.Keychain.Read(ctx, item, w.server.Name)
	if err != nil || !isThere {
		return access{}, false, err
	}
	if json.Unmarshal([]byte(text), &found) != nil || found.Secret == "" {
		return access{}, false, fmt.Errorf("the Keychain has something else under %s for %s", item, w.server.Name)
	}
	return found, true, nil
}

func (w Waker) saveAccess(ctx context.Context, access access) error {
	text, err := json.Marshal(access)
	if err != nil {
		return errors.New("this access can't be saved") // the reason could have the secret
	}
	return w.mac.Keychain.Save(ctx, item, w.server.Name, string(text))
}

// readyAccess is an error until AWS has the function.
func (w Waker) readyAccess(ctx context.Context) (access, error) {
	found, _, err := w.findAccess(ctx)
	if err == nil && !found.canCall() {
		err = fmt.Errorf("%s can't be woken yet, so run apply first", w.server.Name)
	}
	return found, err
}
