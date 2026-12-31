package gate

// This file has a pull request in two forms: as GitHub describes it, and as the agent gets it.

type user struct {
	Login string `json:"login"`
}

type source struct {
	Ref        string `json:"ref"`
	SHA        string `json:"sha"`
	Repository struct {
		FullName string `json:"full_name"`
	} `json:"repo"`
}

type pullRequest struct {
	Number    int    `json:"number"`
	Title     string `json:"title"`
	Body      string `json:"body"`
	State     string `json:"state"`
	IsMerged  bool   `json:"merged"`
	Mergeable *bool  `json:"mergeable"`
	IsDraft   bool   `json:"draft"`
	Address   string `json:"html_url"`
	User      user   `json:"user"`
	Head      source `json:"head"`
	Base      source `json:"base"`
}

type comment struct {
	User      user   `json:"user"`
	State     string `json:"state"`
	CreatedAt string `json:"created_at"`
	Path      string `json:"path"`
	Line      *int   `json:"line"`
	Body      string `json:"body"`
}

// From here on, it is what the agent gets.

type summary struct {
	Number  int    `json:"number"`
	Title   string `json:"title"`
	Author  string `json:"author"`
	Branch  string `json:"branch"`
	Into    string `json:"into"`
	IsDraft bool   `json:"is_draft"`
	Address string `json:"address"`
}

type openedPullRequest struct {
	summary
	Next string `json:"next"`
}

type wholePullRequest struct {
	summary
	Text  string `json:"text"`
	State string `json:"state"`
	// null while GitHub is still finding out.
	CanBeMerged     *bool    `json:"can_be_merged"`
	Tests           any      `json:"tests"`
	Reviews         []remark `json:"reviews"`
	Comments        []remark `json:"comments"`
	CommentsOnLines []remark `json:"comments_on_lines"`
}

type testRun struct {
	Name    string `json:"name"`
	Result  string `json:"result"`
	Address string `json:"address"`
}

type remark struct {
	Author    string `json:"author"`
	State     string `json:"state,omitempty"`
	CreatedAt string `json:"created_at,omitempty"`
	Path      string `json:"path,omitempty"`
	Line      *int   `json:"line,omitzero"`
	Text      string `json:"text"`
}

type addressOnly struct {
	Address string `json:"address"`
}

func summaryOf(found pullRequest) summary {
	return summary{
		Number:  found.Number,
		Title:   found.Title,
		Author:  found.User.Login,
		Branch:  found.Head.Ref,
		Into:    found.Base.Ref,
		IsDraft: found.IsDraft,
		Address: found.Address,
	}
}
