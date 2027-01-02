package wake

import (
	"encoding/json/v2"
	"maps"
	"slices"
	"strings"
	"testing"
)

// valuesOf has each text with this key, at any depth.
func valuesOf(part any, key string) []string {
	var found []string
	switch part := part.(type) {
	case map[string]any:
		if text, isText := part[key].(string); isText {
			found = append(found, text)
		}
		for inner := range maps.Values(part) {
			found = append(found, valuesOf(inner, key)...)
		}
	case []any:
		for _, inner := range part {
			found = append(found, valuesOf(inner, key)...)
		}
	default: // it holds nothing
	}
	return found
}

func TestTheStepsOfTheShortcutFitTogether(t *testing.T) {
	var parts struct {
		Actions []any          `json:"WFWorkflowActions"`
		Other   map[string]any `json:",embed"`
	}
	if err := json.Unmarshal(shortcut, &parts); err != nil || len(parts.Actions) == 0 {
		t.Fatalf("got %d steps, %v", len(parts.Actions), err)
	}
	var results []string
	blocks := map[string]int{}
	for number, action := range parts.Actions {
		for _, used := range valuesOf(action, "OutputUUID") {
			if !slices.Contains(results, used) {
				t.Errorf("step %d uses a result that isn't there yet", number+1)
			}
		}
		results = append(results, valuesOf(action, "UUID")...)
		for _, block := range valuesOf(action, "GroupingIdentifier") {
			blocks[block]++
		}
	}
	for block, steps := range blocks {
		if steps != 2 {
			t.Errorf("block %s has %d ends", block, steps)
		}
	}
}

func TestAppleGetsNoAddress(t *testing.T) {
	if text := string(shortcut); strings.Contains(text, "http") || !strings.Contains(text, listName) {
		t.Error("it has an address, or doesn't read the list")
	}
}
