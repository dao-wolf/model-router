"""Made-up `agy -p --output-format stream-json` output, with the shape of a real run of the tool and no real content.

The shape: one `init` event; `step_update` events (a `user_input` step, `agent_response` steps with
`text_delta`, `tool` steps with `tool_name` and `tool_info`); one final `result` event. A tool step the hook
denied ends in state `ERROR` with `tool_info.error`. The hook log has one JSON line per `PreToolUse` call.
"""
import json

CONVERSATION = "00000000-0000-4000-8000-000000000001"
MODEL = "example-model-medium"
USAGE = {"input_tokens": 2000, "output_tokens": 25, "thinking_tokens": 3, "cache_read_tokens": 0, "total_tokens": 2025}
TOOLS = ["search_web", "run_command", "read_url_content", "call_mcp_tool", "view_file"]


def init(model=MODEL, tools=TOOLS):
    return {"event": "init", "conversation_id": CONVERSATION,
            "init": {"model": model, "cwd": "/home/example/scratch", "tools": list(tools), "permission_mode": "request-review"}}


def step(index, state, step_type, **extra):
    body = {"conversation_id": CONVERSATION, "step_index": index, "state": state, "step_type": step_type}
    body.update(extra)
    return {"event": "step_update", "step_update": body}


def answer_steps(text, first_index=1):
    return [
        step(0, "DONE", "user_input"),
        step(first_index, "ACTIVE", "agent_response", text_delta=text),
        step(first_index, "DONE", "agent_response", text_delta="\n", duration_seconds=2.5, usage=USAGE),
    ]


def tool_steps(index, name, params, denied=True, output=None):
    active = step(index, "ACTIVE", "tool", tool_name=name, tool_info={"name": name, "parameters": params})
    if denied:
        info = {"name": name, "parameters": params, "error": {"type": "TOOL_ERROR", "message": "tool call denied by pre-tool hook: tools are off"}}
        return [active, step(index, "ERROR", "tool", tool_name=name, duration_seconds=0.2, tool_info=info)]
    info = {"name": name, "parameters": params, "output": output or "some fetched content"}
    return [active, step(index, "DONE", "tool", tool_name=name, duration_seconds=0.2, tool_info=info)]


def result(response, status="SUCCESS", usage=USAGE, **extra):
    body = {"conversation_id": CONVERSATION, "status": status, "response": response, "duration_seconds": 2.6, "num_turns": 1, "usage": usage}
    body.update(extra)
    return {"event": "result", "result": body}


def stream(rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


def good_stream(text="1. line 3: a made-up defect\n", model=MODEL):
    return stream([init(model=model), *answer_steps(text), result(text)])


def hook_line(step_index, name, args=None):
    return json.dumps({
        "artifactDirectoryPath": "/home/example/.agent/brain/" + CONVERSATION, "conversationId": CONVERSATION,
        "cwd": "/home/example/scratch", "hookEventName": "PreToolUse", "lastUserInput": "made-up prompt",
        "modelName": MODEL, "rootConversationId": CONVERSATION, "stepIdx": step_index,
        "toolCall": {"args": args or {}, "id": "call_1", "name": name}, "transcriptPath": "/home/example/t.jsonl",
        "workspacePaths": ["/home/example/scratch"],
    }) + "\n"
