package plist

import (
	"bytes"
	"runtime"
	"strings"
	"testing"
)

func TestMacOSTakesTheSettings(t *testing.T) {
	if runtime.GOOS != "darwin" {
		t.Skip("plutil of macOS writes them")
	}
	settings := []byte(`{"Label": "a & b", "KeepAlive": true}`)
	text, err := Text(t.Context(), settings)
	if err != nil || !strings.Contains(string(text), "<string>a &amp; b</string>") || !strings.Contains(string(text), "<true/>") {
		t.Errorf("got %s, %v", text, err)
	}
	if binary, err := Binary(t.Context(), settings); err != nil || !bytes.HasPrefix(binary, []byte("bplist00")) {
		t.Errorf("got %q, %v", binary, err)
	}
	if got, err := Text(t.Context(), []byte("{")); err == nil {
		t.Errorf("got %s", got)
	}
}
