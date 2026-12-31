package github

import (
	"context"
	"encoding/base64"
	"encoding/json/v2"
	"fmt"
	"net/http"
)

const dateLength = len("2027-03-30")

// Site is where to ask. Tests put something else here.
type Site struct {
	Web string
	API string
}

// KeyCheck is what GitHub says about a key.
type KeyCheck struct {
	// Whose key it is. Empty if GitHub doesn't accept it.
	Login string `json:"login"`
	// The day on which it stops working. Empty if there is none.
	Expires string `json:"expires"`
	// Why a project couldn't work with it. Empty if it could.
	Problem string `json:"problem"`
}

// CheckKey says whether a key is good enough for one repository. It only asks, and changes
// nothing at GitHub.
func CheckKey(ctx context.Context, site Site, repository, key string) (KeyCheck, error) {
	user, err := ask(ctx, http.MethodGet, site.API+"/user", forPrograms(key), nil)
	if err != nil {
		return KeyCheck{}, err
	}
	if user.status == http.StatusUnauthorized {
		return KeyCheck{Problem: "GitHub doesn't accept it"}, nil
	}
	var owner struct {
		Login string `json:"login"`
	}
	if !user.isGood() {
		return KeyCheck{}, noProperAnswer(user.status)
	}
	if err := json.Unmarshal(user.text, &owner); err != nil {
		return KeyCheck{}, noProperAnswer(err)
	}
	if owner.Login == "" {
		return KeyCheck{}, noProperAnswer("it doesn't say whose key this is")
	}
	problem, err := problemWith(ctx, site, repository, key)
	expires := user.expires[:min(len(user.expires), dateLength)]
	return KeyCheck{owner.Login, expires, problem}, err
}

func problemWith(ctx context.Context, site Site, repository, key string) (string, error) {
	isOpen, err := opens(ctx, site.API+"/repos/"+repository, forPrograms(key))
	if err != nil {
		return "", err
	}
	if !isOpen {
		return "it doesn't open " + repository, nil
	}
	// The first question of every push. Everyone may read a public repository, so only this
	// shows whether the key may change it.
	push := fmt.Sprintf("%s/%s.git/info/refs?service=git-receive-pack", site.Web, repository)
	mayChange, err := opens(ctx, push, forGit(key))
	if err != nil {
		return "", err
	}
	if !mayChange {
		return "it may not change " + repository, nil
	}
	return "", nil
}

func opens(ctx context.Context, address, signIn string) (bool, error) {
	said, err := ask(ctx, http.MethodGet, address, signIn, nil)
	if err != nil {
		return false, err
	}
	switch said.status {
	case http.StatusOK:
		return true, nil
	// GitHub also says "not found" about a private repository that the key doesn't open.
	case http.StatusUnauthorized, http.StatusForbidden, http.StatusNotFound:
		return false, nil
	default:
		return false, noProperAnswer(said.status)
	}
}

func forPrograms(key string) string { return "Bearer " + key }

func forGit(key string) string {
	return "Basic " + base64.StdEncoding.EncodeToString([]byte("x-access-token:"+key))
}
