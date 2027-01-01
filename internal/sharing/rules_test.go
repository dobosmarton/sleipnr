package sharing

import (
	"path/filepath"
	"strings"
	"testing"
	"unicode"
)

func TestWhichWayAFileMayGo(t *testing.T) {
	app := Folder{ToServer: []string{".env", "keys", "notes/mine"}, BothWays: []string{"notes", "list.yaml"}}
	whole := Folder{BothWays: []string{Everything}}
	for _, one := range []struct {
		folder          Folder
		path            string
		there, comeBack bool
	}{
		{app, ".env", true, false},
		{app, "keys/deep/one", true, false},
		{app, "notes/a.md", true, true},
		{app, "list.yaml", true, true},
		// The stricter rule counts.
		{app, "notes/mine/a.md", true, false},
		// Hidden files are keys and settings.
		{app, "notes/.env", false, false},
		{app, "notes/.git/config", false, false},
		// Not shared, even if the names look alike.
		{app, "list.yaml.old", false, false},
		{app, "keys2", false, false},
		{app, "app/.env", false, false},
		{app, Everything, false, false},
		{app, "keys/../../.bashrc", false, false},
		{app, "keys/a\n", false, false},
		{app, "notes/../../.bashrc", false, false},
		{whole, "deep/a.md", true, true},
		{whole, ".env", false, false},
		{whole, "deep/.x", false, false},
		{whole, Everything, false, false},
		{Folder{}, "a.md", false, false},
	} {
		there, comeBack := one.folder.MayReachServer(one.path), one.folder.MayComeBack(one.path)
		if there != one.there || comeBack != one.comeBack {
			t.Errorf("%q: got %t and %t", one.path, there, comeBack)
		}
	}
}

func TestANameMustBePlain(t *testing.T) {
	for _, name := range []string{"a", "a b.md", "Näher/é.md", "日本/…", "-rf", "a..b", "~"} {
		if !isPlain(name) {
			t.Errorf("%q is refused", name)
		}
	}
	for _, name := range []string{
		"", ".", "..", "/", "/etc/hosts", "a/", "a//b", "./a", "a/.", "../a", "a/../b", "a/..",
		"a\n", "a\x00", "a\x1b[31m", "a\u202etxt", "a\u200b", "a\u00a0b", "a\u2028", "\xff", "a/\xff/b",
	} {
		if isPlain(name) {
			t.Errorf("%q passed", name)
		}
	}
}

// Whatever the name is, it stays in the folder, shows what it is, and is no key that comes back.
func FuzzASharedNameIsSafe(f *testing.F) {
	for _, name := range []string{"a.md", "keys/one", "keys/../.env", "/etc/hosts", "a/.x", "a\n", "\xff", "a\u202etxt", ""} {
		f.Add(name)
	}
	whole := Folder{ToServer: []string{"keys"}, BothWays: []string{Everything}}
	f.Fuzz(func(t *testing.T, name string) {
		if !whole.MayReachServer(name) {
			return
		}
		if !filepath.IsLocal(name) || filepath.Clean(name) != name || name == Everything {
			t.Errorf("%q can lead somewhere else", name)
		}
		if strings.ContainsFunc(name, func(sign rune) bool { return !unicode.IsPrint(sign) }) {
			t.Errorf("%q hides something", name)
		}
		for part := range strings.SplitSeq(name, "/") {
			if whole.MayComeBack(name) && (part[0] == '.' || strings.HasPrefix(name, "keys/")) {
				t.Errorf("%q is a key, and may come back", name)
			}
		}
	})
}

func TestWhatOnlyGoesThereCanBeLarger(t *testing.T) {
	app := Folder{ToServer: []string{".env"}, BothWays: []string{"notes"}}
	if app.MaxBytes(".env") != MaxOneWayBytes || app.MaxBytes("notes/a.md") != MaxFileBytes {
		t.Errorf("got %d and %d", app.MaxBytes(".env"), app.MaxBytes("notes/a.md"))
	}
}
