// Package exchange is the server's half of the sync of shared files. The Mac comes in through the
// [Door], as the file account of a project. What answers it, the [Exchange], runs as the project.
//
// Which files are shared is in a list that only the admin can change, so whoever connects can't
// ask for more. Keys go one way: they can be written here, and never read.
package exchange

import (
	"bufio"
	"errors"
	"io"
	"maps"
	"os"
	"path/filepath"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/sharing"
)

// In nanoseconds, in the year 2116. No file system has a problem with it.
const latestTime = 1 << 62

// Exchange answers one connection.
type Exchange struct {
	work, list string
	watches    map[string]*sharing.Watch
}

// New is about the project folders in work. The list says what they share.
func New(work, list string) *Exchange {
	return &Exchange{work, list, map[string]*sharing.Watch{}}
}

// Serve ends when the Mac has no more requests, or after the first wrong one.
func (e *Exchange) Serve(requests io.Reader, answers io.Writer) error {
	if _, err := io.WriteString(answers, greeting+"\n"); err != nil {
		return err
	}
	mac := bufio.NewReaderSize(requests, maxLineBytes)
	for {
		request, err := receive(mac)
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		answer, err := e.answer(request, mac)
		if err != nil {
			return err
		}
		if err := answer.send(answers); err != nil {
			return err
		}
	}
}

func (e *Exchange) answer(r request, mac io.Reader) (answer, error) {
	list, err := sharing.ReadList(e.list)
	if err != nil {
		return answer{}, err
	}
	if r.Do == "look" {
		folders, err := e.look(list)
		return answer{about: looked{folders}}, err
	}
	shared := list[r.Folder]
	if !shared.MayReachServer(r.Name) {
		return answer{}, errors.New("this file isn't shared")
	}
	root, err := os.OpenRoot(filepath.Join(e.work, r.Folder))
	if err != nil {
		return answer{}, err
	}
	defer func() { _ = root.Close() }()
	switch r.Do {
	case "get":
		return get(root, shared, r)
	case "put":
		return put(root, shared, r, mac)
	case "delete":
		isDone, err := sharing.Delete(root, r.Name, r.Expected)
		return answer{about: done{isDone}}, err
	default:
		return answer{}, errors.New("there is no such request")
	}
}

func get(root *os.Root, shared sharing.Folder, r request) (answer, error) {
	if !shared.MayComeBack(r.Name) {
		return answer{}, errors.New("this file goes only to the server")
	}
	file, err := sharing.Read(root, r.Name)
	return answer{about: got{len(file.Contents), file.Modified}, contents: file.Contents}, err
}

func put(root *os.Root, shared sharing.Folder, r request, mac io.Reader) (answer, error) {
	if !isAllowed(r.Size, shared.MaxBytes(r.Name)) || !isAllowed(r.Modified, latestTime) {
		return answer{}, errors.New("this number is not allowed")
	}
	contents, err := receiveContents(mac, r.Size)
	if err != nil {
		return answer{}, err
	}
	isDone, err := sharing.Write(root, r.Name, sharing.File{Contents: contents, Modified: r.Modified}, r.Expected)
	return answer{about: done{isDone}}, err
}

func isAllowed(number, most int64) bool { return 0 <= number && number <= most }

// look is about the folders that are there. A project may not have its code yet.
func (e *Exchange) look(list sharing.List) (map[string]folder, error) {
	found := map[string]folder{}
	for _, name := range slices.Sorted(maps.Keys(list)) {
		one, err := e.lookInto(name, list[name])
		if errors.Is(err, errNotThere) {
			continue
		}
		if err != nil {
			return nil, err
		}
		found[name] = one
	}
	return found, nil
}

func (e *Exchange) lookInto(name string, shared sharing.Folder) (folder, error) {
	root, id, err := openProject(filepath.Join(e.work, name), shared)
	if err != nil {
		return folder{}, err
	}
	defer func() { _ = root.Close() }()
	if e.watches[name] == nil {
		e.watches[name] = &sharing.Watch{}
	}
	look, err := e.watches[name].Look(root, shared)
	return folder{id, shared, look}, err
}
