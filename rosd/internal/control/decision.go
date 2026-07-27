// Package control decides how a live human "control" state should steer a local Claude Code
// session at each hook boundary (atlas #453). It is PURE + synchronous: the daemon caches the
// session's control state from the server's control queue out-of-band, and the hook fast-path
// calls Decide() to answer in microseconds with no network in the loop — the low-latency core.
package control

import "encoding/json"

// State is the daemon's cached view of a session's live control queue.
type State struct {
	// PendingRedirect: a teammate's instruction to inject when the agent next stops.
	PendingRedirect string
	// PendingContext: text to add on the next user-prompt submit.
	PendingContext string
	// Paused: a teammate paused the session — gate tool calls for approval.
	Paused bool
	// ToolDecisions: explicit per-tool-use remote approvals (toolUseID -> allow|deny|ask).
	ToolDecisions map[string]string
	// Driver: who currently holds the wheel (for timeline attribution).
	Driver string
}

// Event is the subset of a Claude Code hook payload the decision needs.
type Event struct {
	Name      string // Stop | SubagentStop | PreToolUse | UserPromptSubmit | ...
	ToolName  string
	ToolUseID string
}

// ActionKind enumerates what the daemon tells the hook to do.
type ActionKind string

const (
	Continue ActionKind = "continue" // no interference — normal Claude Code flow
	Inject   ActionKind = "inject"   // Stop: block + continue with Message as the instruction
	Context  ActionKind = "context"  // UserPromptSubmit: add Message as context
	Gate     ActionKind = "gate"     // PreToolUse: allow|deny|ask via ToolPermission
)

// Action is the normalized decision; RenderHookJSON turns it into Claude Code's wire schema.
type Action struct {
	Kind           ActionKind
	Message        string
	ToolPermission string // allow | deny | ask (when Kind == Gate)
	Attribution    string // the driver who caused it (recorded on the timeline)
}

// Decide maps (hook event, cached control state) to an action. Pure — the hot path.
func Decide(ev Event, st State) Action {
	switch ev.Name {
	case "Stop", "SubagentStop":
		if st.PendingRedirect != "" {
			return Action{Kind: Inject, Message: st.PendingRedirect, Attribution: st.Driver}
		}
	case "UserPromptSubmit":
		if st.PendingContext != "" {
			return Action{Kind: Context, Message: st.PendingContext, Attribution: st.Driver}
		}
	case "PreToolUse":
		if d, ok := st.ToolDecisions[ev.ToolUseID]; ok && d != "" {
			return Action{Kind: Gate, ToolPermission: d, Attribution: st.Driver,
				Message: "remote decision by " + st.Driver}
		}
		if st.Paused {
			return Action{Kind: Gate, ToolPermission: "ask", Attribution: st.Driver,
				Message: "session paused by " + st.Driver + " — awaiting approval"}
		}
	}
	return Action{Kind: Continue}
}

// RenderHookJSON serializes an Action into the exact stdout JSON Claude Code expects for `ev`.
// Continue -> "{}" (no effect on the session).
func RenderHookJSON(ev Event, a Action) []byte {
	var out map[string]any
	switch a.Kind {
	case Inject:
		out = map[string]any{"decision": "block", "reason": a.Message}
	case Context:
		out = map[string]any{"hookSpecificOutput": map[string]any{
			"hookEventName": "UserPromptSubmit", "additionalContext": a.Message}}
	case Gate:
		out = map[string]any{"hookSpecificOutput": map[string]any{
			"hookEventName":            "PreToolUse",
			"permissionDecision":       a.ToolPermission,
			"permissionDecisionReason": a.Message}}
	default:
		out = map[string]any{}
	}
	b, _ := json.Marshal(out)
	return b
}
