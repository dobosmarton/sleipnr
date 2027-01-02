package filesync

import "testing"

// everyCase has each way in which a file can be here, there, and have been before.
func everyCase(check func(here, there, before version)) {
	versions := []version{none, {true, "a"}, {true, "b"}, {true, "c"}, unsettled}
	for _, here := range versions {
		for _, there := range versions {
			for _, before := range versions {
				check(here, there, before)
			}
		}
	}
}

func losesTheFileHere(act act) bool { return act == fetch || act == deleteHere }

func TestYourOwnChangesAreNeverOverwritten(t *testing.T) {
	everyCase(func(here, there, before version) {
		if act := decide(here, there, before); losesTheFileHere(act) && here != none && here != before {
			t.Errorf("%v %v %v: got %v", here, there, before, act)
		}
	})
}

func TestTheAgentsChangesAreKeptSomewhere(t *testing.T) {
	everyCase(func(here, there, before version) {
		if act := decide(here, there, before); (act == send || act == deleteThere) && there != none && there != before {
			t.Errorf("%v %v %v: got %v", here, there, before, act)
		}
	})
}

func TestWhatGoesOneWayNeverChangesOnThisMac(t *testing.T) {
	everyCase(func(here, there, before version) {
		for _, act := range []act{decideOneWay(here, there, before), decideCopy(here, there, before)} {
			if losesTheFileHere(act) || act == sendAndKeepOther {
				t.Errorf("%v %v %v: got %v", here, there, before, act)
			}
		}
	})
}

func TestAnAgentKeepsItsCopyUntilYoursChanges(t *testing.T) {
	everyCase(func(here, there, before version) {
		act := decideCopy(here, there, before)
		isNew := here != none && here != unsettled && there != unsettled && here != before && here != there
		if here == before && there != none && act == send {
			t.Errorf("%v %v %v: yours replaced it", here, there, before)
		}
		if isNew && act != send {
			t.Errorf("%v %v %v: got %v for a new version", here, there, before, act)
		}
	})
}

func TestAHalfWrittenFileIsLeftAlone(t *testing.T) {
	everyCase(func(here, there, before version) {
		for _, act := range []act{decide(here, there, before), decideOneWay(here, there, before), decideCopy(here, there, before)} {
			if isHalf := here == unsettled || there == unsettled; isHalf != (act == wait) {
				t.Errorf("%v %v %v: got %v", here, there, before, act)
			}
		}
	})
}
