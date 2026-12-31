package door

import (
	"bufio"
	"context"
	"encoding/json/jsontext"
	"encoding/json/v2"
	"errors"
	"fmt"
	"io"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/protocol"
)

const (
	mcpVersion      = "2025-06-18"
	unreadable      = -32700
	noSuchMethod    = -32601
	wrongParameters = -32602
)

type message struct {
	// Without one, it is a note that nobody waits for.
	ID         jsontext.Value `json:"id"`
	Method     string         `json:"method"`
	Parameters jsontext.Value `json:"params"`
}

type reply struct {
	Version string         `json:"jsonrpc"`
	ID      jsontext.Value `json:"id"`
	Result  any            `json:"result,omitzero"`
	Error   *problem       `json:"error,omitzero"`
}

type problem struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
}

type toolCall struct {
	Name      protocol.Wish `json:"name"`
	Arguments arguments     `json:"arguments"`
}

// arguments are what the agent gives to a tool. Only the gatekeeper looks at them.
type arguments map[string]jsontext.Value

type toolResult struct {
	Content []content `json:"content"`
	IsError bool      `json:"isError"`
}

type content struct {
	Type string `json:"type"`
	Text string `json:"text"`
}

// ServeTools offers the tools to an agent. It runs in the project's account and only passes
// them on.
//
// It speaks MCP, the protocol for tools of coding agents: one message in JSON per line. The
// tool that confirms a push is marked so that the agent's program asks you on every call. That
// protects you from mistakes. A hostile program in the project could go around it, and would
// still be held by all the other rules of the gatekeeper.
func ServeTools(ctx context.Context, messages io.Reader, answers io.Writer) error {
	lines := bufio.NewReader(messages)
	for {
		line, err := lines.ReadBytes('\n')
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		answer := replyTo(ctx, line)
		if answer == nil {
			continue
		}
		text, err := protocol.EncodeLine(answer)
		if err != nil {
			return err
		}
		if _, err := answers.Write(text); err != nil {
			return err
		}
	}
}

// replyTo is nil if nobody waits for a reply.
func replyTo(ctx context.Context, line []byte) *reply {
	var asked message
	if err := json.Unmarshal(line, &asked); err != nil {
		return &reply{Version: "2.0", ID: jsontext.Value("null"), Error: &problem{unreadable, err.Error()}}
	}
	if asked.ID == nil {
		return nil
	}
	result, failed := resultOf(ctx, asked)
	return &reply{Version: "2.0", ID: asked.ID, Result: result, Error: failed}
}

func resultOf(ctx context.Context, asked message) (any, *problem) {
	switch asked.Method {
	case "initialize":
		return map[string]any{
			"protocolVersion": mcpVersion,
			"capabilities":    map[string]any{"tools": struct{}{}},
			"serverInfo":      map[string]string{"name": "sleipnr", "version": "1"},
		}, nil
	case "ping":
		return struct{}{}, nil
	case "tools/list":
		return map[string][]tool{"tools": tools}, nil
	case "tools/call":
		return call(ctx, asked.Parameters)
	default:
		return nil, &problem{noSuchMethod, "There is no such method."}
	}
}

// call passes on a wish. Of the tool that confirms a push, Claude Code sends this only after
// your yes.
func call(ctx context.Context, parameters jsontext.Value) (any, *problem) {
	var wanted toolCall
	if err := json.Unmarshal(parameters, &wanted); err != nil {
		return nil, &problem{wrongParameters, err.Error()}
	}
	if !slices.ContainsFunc(tools, func(one tool) bool { return one.Name == wanted.Name }) {
		return nil, &problem{wrongParameters, fmt.Sprintf("There is no tool %q.", wanted.Name)}
	}
	if wanted.Arguments == nil {
		return nil, &problem{wrongParameters, "The arguments are missing."}
	}
	result, err := ask(ctx, wanted.Name, wanted.Arguments)
	if err != nil {
		return textResult(err.Error(), true), nil
	}
	return textResult(string(result), false), nil
}

func textResult(text string, isError bool) toolResult {
	return toolResult{Content: []content{{"text", text}}, IsError: isError}
}
