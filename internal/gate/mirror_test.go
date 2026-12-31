package gate

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/dobosmarton/sleipnr/internal/fakegithub"
	"github.com/dobosmarton/sleipnr/internal/github"
)

const fetch = "GET /me/app.git/info/refs"

// The sign-in is a part of the address, because the real one is only for GitHub.
func mirrorOf(t *testing.T, site *fakegithub.Site) *mirror {
	t.Helper()
	address := strings.Replace(site.Address, "://", "://me:made-up@", 1)
	return &mirror{folder: filepath.Join(t.TempDir(), "copy"), address: address + "/me/app.git"}
}

func TestGitCallsAKeyThatExpiredSo(t *testing.T) {
	site := fakegithub.Start(t)
	site.Set(fetch, fakegithub.Answer{Status: 401, Content: ""})
	if err := mirrorOf(t, site).refresh(t.Context()); !errors.Is(err, github.ErrKeyRefused) {
		t.Errorf("got %v", err)
	}
}

func TestOtherProblemsKeepTheirReason(t *testing.T) {
	expectError(t, mirrorOf(t, fakegithub.Start(t)).refresh(t.Context()), "not found")
}

func TestTheKeyIsNeitherInTheAddressNorInASetting(t *testing.T) {
	s := newSettings(t, "https://github.com")
	copyOf, err := openMirror(s, "me/app")
	noError(t, err)
	if copyOf.address != "https://github.com/me/app.git" {
		t.Errorf("got %s", copyOf.address)
	}
	var withKey []string
	for _, one := range copyOf.signIn {
		if strings.Contains(one, madeUp) {
			withKey = append(withKey, one)
		}
	}
	if !slices.Equal(withKey, []string{keyVariable + "=" + madeUp}) {
		t.Errorf("got %q", withKey)
	}
	withoutKey, err := openMirror(s, "me/new")
	if err != nil || withoutKey.signIn != nil {
		t.Errorf("got %q, %v", withoutKey.signIn, err)
	}
}

func TestGitGetsTheKeyOnlyForGitHub(t *testing.T) {
	t.Setenv("GIT_ASKPASS", "")
	t.Setenv("SSH_ASKPASS", "")
	copyOf, err := openMirror(newSettings(t, "https://github.com"), "me/app")
	noError(t, err)
	noError(t, os.MkdirAll(copyOf.folder, 0o700))
	found, err := copyOf.gitWith(t.Context(), "protocol=https\nhost=github.com\n\n", "credential", "fill")
	noError(t, err)
	if !strings.Contains(found, "username=x-access-token\npassword="+madeUp+"\n") {
		t.Errorf("got %q", found)
	}
	found, err = copyOf.gitWith(t.Context(), "protocol=https\nhost=example.com\n\n", "credential", "fill")
	if err == nil {
		t.Errorf("another site got %q", found)
	}
}

func TestSettingsOfTheAccountDoNotCount(t *testing.T) {
	settings := filepath.Join(t.TempDir(), "settings")
	write(t, settings, "[sleipnr]\n\tprobe = found\n")
	t.Setenv("GIT_CONFIG_GLOBAL", settings)
	copyOf := &mirror{folder: t.TempDir()}
	if found, err := copyOf.git(t.Context(), "config", "--get", "sleipnr.probe"); err == nil {
		t.Errorf("Git reads them: %q", found)
	}
}

// Of two variables with the same name, Git takes the first. That one can come from outside.
func TestOurOwnValuesReplaceTheOldOnes(t *testing.T) {
	t.Setenv("GIT_CONFIG_GLOBAL", "/somewhere/else")
	t.Setenv(onlyAboutOurCopy, "/quarantine")
	var found []string
	for _, one := range environmentWith(alone) {
		if name := nameOf(one); name == "GIT_CONFIG_GLOBAL" || name == onlyAboutOurCopy {
			found = append(found, one)
		}
	}
	if !slices.Equal(found, []string{"GIT_CONFIG_GLOBAL=/dev/null"}) {
		t.Errorf("got %q", found)
	}
}
