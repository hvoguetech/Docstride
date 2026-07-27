// Command rosd is the companion daemon that makes a local Claude Code session joinable —
// watch, redirect, approve, and hand off (atlas #453). This scaffold wires the hook fast-path
// decision core; the server control subscriber, transcript tailer, and unix-socket server land
// in follow-up children (#453). The design keeps the network OUT of the hook path: the daemon
// caches control state out-of-band and answers hooks locally in microseconds.
package main

import (
	"fmt"
	"os"

	"github.com/marut/atlas/rosd/internal/control"
)

const version = "0.0.1"

func main() {
	if len(os.Args) < 2 {
		fmt.Printf("rosd %s — companion daemon for multiplayer local agent sessions\n", version)
		fmt.Println("usage: rosd <version|hook>")
		return
	}
	switch os.Args[1] {
	case "version":
		fmt.Println(version)
	case "hook":
		// Fast path: read the hook event name and answer from cached control state.
		// TODO(#453): read live State over the daemon's unix socket; empty state for now
		// (empty state => "{}", i.e. no interference with the session).
		name := os.Getenv("CLAUDE_HOOK_EVENT")
		if len(os.Args) > 2 {
			name = os.Args[2]
		}
		ev := control.Event{Name: name}
		act := control.Decide(ev, control.State{})
		os.Stdout.Write(control.RenderHookJSON(ev, act))
	default:
		fmt.Fprintf(os.Stderr, "unknown command: %s\n", os.Args[1])
		os.Exit(2)
	}
}
