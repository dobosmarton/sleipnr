package config

import "testing"

func TestWhereAFolderIsOnBothSides(t *testing.T) {
	for _, one := range []struct {
		source      Source
		here, there string
	}{
		{Source{Place: "/code/app"}, "/code/app", "app"},
		{Source{Place: "/code/My App (new)/"}, "/code/My App (new)/", "My-App-new"},
		{Source{Place: "/code/.dotfiles"}, "/code/.dotfiles", "dotfiles"},
		{Source{Place: "https://example.com/me/app.git"}, "", "app"},
		{Source{Place: "https://example.com/me/app.git", Folder: "/code/other"}, "/code/other", "app"},
		{Source{Place: "git@example.com:app.git", Folder: "/code/other"}, "/code/other", "app"},
		{Source{Place: "ssh://git@example.com/me/app"}, "", "app"},
		// Only a folder, even if it looks a bit like an address.
		{Source{Place: "/code/a@b:c d"}, "/code/a@b:c d", "c-d"},
	} {
		there, err := one.source.FolderThere()
		if here := one.source.FolderHere(); err != nil || here != one.here || there != one.there {
			t.Errorf("%v: got %q and %q, %v", one.source, here, there, err)
		}
	}
	for _, place := range []string{"/", "/code/...", "/code/日本"} {
		if there, err := (Source{Place: place}).FolderThere(); err == nil {
			t.Errorf("%s: got %q", place, there)
		}
	}
}
