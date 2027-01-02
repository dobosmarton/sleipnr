package tailscale

import (
	"encoding/json/jsontext"
	"encoding/json/v2"
	"slices"
	"strings"
)

// How many lines around a change are shown, so that you see where it is.
const around = 3

type line struct {
	// It is on both sides, or only on one.
	sign, text string
}

const (
	same = "  "
	gone = "- "
	more = "+ "
)

// differences has the lines that Tailscale has now and the code doesn't, and the other way round. It is
// empty if both are the same.
func differences(now, inCode any) ([]string, error) {
	before, err := asLines(now)
	if err != nil {
		return nil, err
	}
	after, err := asLines(inCode)
	if err != nil {
		return nil, err
	}
	return onlyAroundChanges(compare(before, after)), nil
}

// asLines looks the same for the same value: its names are always in the same order.
func asLines(value any) ([]string, error) {
	text, err := json.Marshal(value)
	if err != nil {
		return nil, err
	}
	sorted := jsontext.Value(text)
	err = sorted.Format(jsontext.ReorderRawObjects(true), jsontext.WithIndent("  "))
	return strings.Split(string(sorted), "\n"), err
}

// compare keeps as many lines as possible.
func compare(before, after []string) []line {
	// How many lines stay the same from here on, for each place in both.
	stay := make([][]int, len(before)+1)
	for row := range stay {
		stay[row] = make([]int, len(after)+1)
	}
	for row, old := range slices.Backward(before) {
		for column, fresh := range slices.Backward(after) {
			if old == fresh {
				stay[row][column] = stay[row+1][column+1] + 1
			} else {
				stay[row][column] = max(stay[row+1][column], stay[row][column+1])
			}
		}
	}
	var lines []line
	row, column := 0, 0
	for row < len(before) && column < len(after) {
		switch {
		case before[row] == after[column]:
			lines = append(lines, line{same, before[row]})
			row, column = row+1, column+1
		case stay[row+1][column] >= stay[row][column+1]:
			lines = append(lines, line{gone, before[row]})
			row++
		default:
			lines = append(lines, line{more, after[column]})
			column++
		}
	}
	for ; row < len(before); row++ {
		lines = append(lines, line{gone, before[row]})
	}
	for ; column < len(after); column++ {
		lines = append(lines, line{more, after[column]})
	}
	return lines
}

func onlyAroundChanges(lines []line) []string {
	isShown := make([]bool, len(lines))
	for number, one := range lines {
		if one.sign != same {
			for near := max(0, number-around); near <= min(len(lines)-1, number+around); near++ {
				isShown[near] = true
			}
		}
	}
	var shown []string
	for number, one := range lines {
		switch {
		case isShown[number]:
			shown = append(shown, one.sign+one.text)
		case number > 0 && isShown[number-1]:
			shown = append(shown, same+"...")
		}
	}
	return shown
}
