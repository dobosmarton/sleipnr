package progress

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"testing/synctest"
	"time"
)

func TestInATerminalTheLineMovesAndIsGoneAfterwards(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var says strings.Builder
		done := moving(&says, "Working")
		time.Sleep(1500 * time.Millisecond)
		done()
		done()
		if expected := clean + "Working ... 0s" + clean + "Working ... 1s" + clean; says.String() != expected {
			t.Errorf("got %q", says.String())
		}
	})
}

func TestElsewhereItIsAnOrdinaryLine(t *testing.T) {
	path := filepath.Join(t.TempDir(), "log")
	log, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	Working(log, "Working")()
	if err := log.Close(); err != nil {
		t.Fatal(err)
	}
	if text, err := os.ReadFile(path); err != nil || string(text) != "Working ...\n" {
		t.Errorf("got %q, %v", text, err)
	}
}
