package protocol

import (
	"bytes"
	"errors"
	"strconv"
	"strings"
	"testing"
)

func TestGitCanReadARefusal(t *testing.T) {
	if got := string(EncodeRefusal("No.")); got != "000cERR No.\n" {
		t.Errorf("got %q", got)
	}
}

func TestAReasonArrivesAsItWas(t *testing.T) {
	for _, reason := range []string{"No.", "Not ERR here.", "Näher\nerklärt"} {
		_, err := DecodeAnswer(EncodeRefusal(reason))
		if refusal, isOne := errors.AsType[RefusalError](err); !isOne || string(refusal) != reason {
			t.Errorf("%q became %v", reason, err)
		}
	}
}

func TestALongReasonStillFits(t *testing.T) {
	message := EncodeRefusal(strings.Repeat("ä", 100_000))
	length, err := strconv.ParseInt(string(message[:lengthDigits]), 16, 64)
	if err != nil || int(length) != len(message) || length != 65520 {
		t.Errorf("it says %d, and has %d: %v", length, len(message), err)
	}
	if _, err := DecodeAnswer(message); !strings.HasPrefix(err.Error(), "ää") {
		t.Errorf("got %.20v", err)
	}
}

// Also if someone wrote a comment that looks like a refusal.
func TestAResultArrivesAsItWas(t *testing.T) {
	for _, result := range []any{struct{}{}, map[string]string{"text": "0012ERR ä <b>\n", "a": "", "z": ""}} {
		sent, err := EncodeLine(result)
		if err != nil {
			t.Fatal(err)
		}
		got, err := DecodeAnswer(sent)
		if err != nil || string(got)+"\n" != string(sent) {
			t.Errorf("%s became %s, %v", sent, got, err)
		}
	}
}

func TestSilenceIsNoSuccess(t *testing.T) {
	for _, answer := range []string{"", `{"number": 7`} {
		if _, err := DecodeAnswer([]byte(answer)); err == nil {
			t.Errorf("%q passed as a result", answer)
		}
	}
}

func TestALineIsAlwaysTheSame(t *testing.T) {
	value := map[string]int{}
	for number := range 20 {
		value[strconv.Itoa(number)] = number
	}
	first, err := EncodeLine(value)
	if err != nil {
		t.Fatal(err)
	}
	for range 5 {
		if again, err := EncodeLine(value); err != nil || !bytes.Equal(again, first) {
			t.Fatalf("got %s, %v instead of %s", again, err, first)
		}
	}
}

func FuzzGitAlwaysKnowsHowLongARefusalIs(f *testing.F) {
	for _, reason := range []string{"", "No.", "Näher\nerklärt", "\xff\x00", strings.Repeat("ä", mostBytes)} {
		f.Add(reason)
	}
	f.Fuzz(func(t *testing.T, reason string) {
		message := EncodeRefusal(reason)
		length, err := strconv.ParseInt(string(message[:lengthDigits]), 16, 64)
		if err != nil || int(length) != len(message) {
			t.Errorf("it says %d, and has %d: %v", length, len(message), err)
		}
		if _, err := DecodeAnswer(message); err == nil {
			t.Errorf("%q passed as a success", reason)
		}
	})
}
