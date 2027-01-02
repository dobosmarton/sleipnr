package wire

import (
	"encoding/json/v2"
	"errors"
	"io"
	"strings"
	"testing"
)

func TestTheOtherSideGetsWhatWasSent(t *testing.T) {
	var sent strings.Builder
	for _, contents := range []string{"one\n{}\n", "", "two"} {
		if err := Send(&sent, Got{Size: int64(len(contents)), Modified: 1}, []byte(contents)); err != nil {
			t.Fatal(err)
		}
	}
	from := NewReader(strings.NewReader(sent.String()))
	for _, expected := range []string{"one\n{}\n", "", "two"} {
		line, err := ReceiveLine(from)
		if err != nil {
			t.Fatal(err)
		}
		var about Got
		if err := json.Unmarshal(line, &about); err != nil {
			t.Fatal(err)
		}
		if contents, err := ReceiveContents(from, about.Size); err != nil || string(contents) != expected {
			t.Errorf("got %q, %v", contents, err)
		}
	}
	if line, err := ReceiveLine(from); !errors.Is(err, io.EOF) {
		t.Errorf("after the last one: %q, %v", line, err)
	}
}

func TestAnEndInTheMiddleIsNotHowTheOtherSideLeaves(t *testing.T) {
	if line, err := ReceiveLine(NewReader(strings.NewReader("{"))); err == nil || errors.Is(err, io.EOF) {
		t.Errorf("got %q, %v", line, err)
	}
	for _, contents := range []string{"", "ab"} {
		if got, err := ReceiveContents(strings.NewReader(contents), 3); err == nil || errors.Is(err, io.EOF) {
			t.Errorf("got %q, %v", got, err)
		}
	}
}

// The server must not learn how much is on the disk of the Mac, and has no use for it.
func TestTheSizeOfALookIsNotSent(t *testing.T) {
	line, err := json.Marshal(Folder{Size: 1})
	if err != nil || strings.Contains(strings.ToLower(string(line)), "size") {
		t.Errorf("got %s, %v", line, err)
	}
}
