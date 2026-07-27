package control

import (
	"encoding/json"
	"testing"
)

func TestStopInjectsPendingRedirect(t *testing.T) {
	a := Decide(Event{Name: "Stop"}, State{PendingRedirect: "also handle the empty-list case", Driver: "alice"})
	if a.Kind != Inject || a.Message != "also handle the empty-list case" || a.Attribution != "alice" {
		t.Fatalf("got %+v", a)
	}
	var m map[string]any
	json.Unmarshal(RenderHookJSON(Event{Name: "Stop"}, a), &m)
	if m["decision"] != "block" || m["reason"] != "also handle the empty-list case" {
		t.Fatalf("wire: %v", m)
	}
}

func TestStopWithoutRedirectContinues(t *testing.T) {
	a := Decide(Event{Name: "Stop"}, State{})
	if a.Kind != Continue {
		t.Fatalf("got %+v", a)
	}
	if string(RenderHookJSON(Event{Name: "Stop"}, a)) != "{}" {
		t.Fatalf("expected empty object, got %s", RenderHookJSON(Event{Name: "Stop"}, a))
	}
}

func TestUserPromptSubmitInjectsContext(t *testing.T) {
	a := Decide(Event{Name: "UserPromptSubmit"}, State{PendingContext: "Bob: use the v2 API", Driver: "bob"})
	if a.Kind != Context || a.Message != "Bob: use the v2 API" {
		t.Fatalf("got %+v", a)
	}
}

func TestPreToolUseRemoteDeny(t *testing.T) {
	st := State{ToolDecisions: map[string]string{"tu_1": "deny"}, Driver: "carol"}
	a := Decide(Event{Name: "PreToolUse", ToolName: "Bash", ToolUseID: "tu_1"}, st)
	if a.Kind != Gate || a.ToolPermission != "deny" {
		t.Fatalf("got %+v", a)
	}
	var m map[string]any
	json.Unmarshal(RenderHookJSON(Event{Name: "PreToolUse", ToolUseID: "tu_1"}, a), &m)
	hso, ok := m["hookSpecificOutput"].(map[string]any)
	if !ok || hso["permissionDecision"] != "deny" {
		t.Fatalf("wire: %v", m)
	}
}

func TestPreToolUsePausedAsks(t *testing.T) {
	a := Decide(Event{Name: "PreToolUse", ToolUseID: "x"}, State{Paused: true, Driver: "dan"})
	if a.Kind != Gate || a.ToolPermission != "ask" {
		t.Fatalf("got %+v", a)
	}
}

func TestPreToolUseDefaultDoesNotInterfere(t *testing.T) {
	a := Decide(Event{Name: "PreToolUse", ToolUseID: "x"}, State{})
	if a.Kind != Continue {
		t.Fatalf("expected Continue (Claude's own permission flow), got %+v", a)
	}
}
