package keychain

import (
	"encoding/hex"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const secret = `{"secret":"a b"}`

// fake runs this script in the place of the real one. Everything it hears is in the files there.
func fake(t *testing.T, script string) (_ Keychain, heard func(name string) string) {
	t.Helper()
	folder := t.TempDir()
	path := filepath.Join(folder, "security")
	start := "#!/bin/sh\ncd '" + folder + "'\necho \"$*\" >> words\n[ \"$1\" != -i ] || { cat >> input; exit 0; }\n"
	if err := os.WriteFile(path, []byte(start+script), 0o700); err != nil {
		t.Fatal(err)
	}
	return Keychain{path}, func(name string) string {
		text, err := os.ReadFile(filepath.Join(folder, name))
		if err != nil {
			t.Error(err)
		}
		return string(text)
	}
}

func TestOnlyAMissingItemIsNotThere(t *testing.T) {
	missing, _ := fake(t, "exit 44")
	if _, isThere, err := missing.Read(t.Context(), "item", "dev1"); isThere || err != nil {
		t.Errorf("got %v, %v", isThere, err)
	}
	for _, script := range []string{"exit 128", "exit 36", "kill -9 $$"} { // you refused, or it is locked
		refused, _ := fake(t, script)
		if _, _, err := refused.Read(t.Context(), "item", "dev1"); err == nil {
			t.Errorf("%s: it looks as if there is no such item", script)
		}
	}
}

func TestAnItemThatIsGoneAlreadyIsDeleted(t *testing.T) {
	for script, isDeleted := range map[string]bool{"exit 0": true, "exit 44": true, "exit 36": false} {
		keychain, heard := fake(t, script)
		if err := keychain.Delete(t.Context(), "item", "dev1"); (err == nil) != isDeleted {
			t.Errorf("%s: got %v", script, err)
		}
		if words := heard("words"); words != "delete-generic-password -s item -a dev1\n" {
			t.Errorf("got %q", words)
		}
	}
}

func TestOtherProgramsCanNotSeeTheSecret(t *testing.T) {
	keychain, heard := fake(t, "echo '"+secret+"'")
	if err := keychain.Save(t.Context(), "item", "dev1", secret); err != nil {
		t.Fatal(err)
	}
	hidden := hex.EncodeToString([]byte(secret))
	if words := heard("words"); strings.Contains(words, secret) || strings.Contains(words, hidden) {
		t.Errorf("every program could read %q", words)
	}
	if input := heard("input"); input != "add-generic-password -U -s item -a dev1 -X "+hidden+"\n" {
		t.Errorf("got %q", input)
	}
}

func TestASecretThatWasNotSavedIsAProblem(t *testing.T) {
	for _, script := range []string{"echo 'an older one'", "exit 44", "exit 36"} {
		keychain, _ := fake(t, script)
		err := keychain.Save(t.Context(), "item", "dev1", secret)
		if err == nil || !strings.Contains(err.Error(), "did not save") || strings.Contains(err.Error(), secret) {
			t.Errorf("%s: got %v", script, err)
		}
	}
}

func TestANameCanNotBecomeACommand(t *testing.T) {
	for _, name := range []string{"", "dev1 -T /bin/sh", "dev1\ndelete-keychain"} {
		keychain, _ := fake(t, "echo '"+secret+"'")
		if err := keychain.Save(t.Context(), "item", name, secret); err == nil {
			t.Errorf("it took %q", name)
		}
	}
}

func TestAGuardedItemIsReadByNobodyWithoutYou(t *testing.T) {
	keychain, heard := fake(t, `echo '    "acct"<blob>="kNEW"'`)
	if err := keychain.SaveGuarded(t.Context(), "item", "kNEW", secret); err != nil {
		t.Fatal(err)
	}
	hidden := hex.EncodeToString([]byte(secret))
	if input := heard("input"); input != `add-generic-password -U -s item -a kNEW -T "" -X `+hidden+"\n" {
		t.Errorf("got %q", input)
	}
	// The older one goes first, because -U would keep who may read it. And nothing asks for the secret.
	if words := heard("words"); words != "delete-generic-password -s item\n-i\nfind-generic-password -s item\n" {
		t.Errorf("got %q", words)
	}
}

func TestAGuardedItemThatWasNotSavedIsAProblem(t *testing.T) {
	for _, script := range []string{`echo '"acct"<blob>="kOLD"'`, "echo", "exit 44", "exit 36"} {
		keychain, _ := fake(t, script)
		if err := keychain.SaveGuarded(t.Context(), "item", "kNEW", secret); err == nil || strings.Contains(err.Error(), secret) {
			t.Errorf("%s: got %v", script, err)
		}
	}
}

func TestTheAccountOfAnItem(t *testing.T) {
	for script, expected := range map[string]string{`echo '    "acct"<blob>="kOWN"'`: "kOWN", "exit 44": ""} {
		keychain, heard := fake(t, script)
		account, isThere, err := keychain.Account(t.Context(), "item")
		if err != nil || account != expected || isThere != (expected != "") {
			t.Errorf("%s: got %q, %v, %v", script, account, isThere, err)
		}
		if strings.Contains(heard("words"), "-w") {
			t.Error("macOS would ask you for the secret")
		}
	}
	for _, script := range []string{"echo", "exit 36", "exit 128"} {
		keychain, _ := fake(t, script)
		if _, _, err := keychain.Account(t.Context(), "item"); err == nil {
			t.Errorf("%s: it looks as if there is no such item", script)
		}
	}
}
