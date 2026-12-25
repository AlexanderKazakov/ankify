"""Claude Code as the AI client of an app user.

A journey sends the messages of the app user. A real model answers them and calls the
tools of the public server.

Claude Code runs here like a chat website and not like a coding agent: in an empty
folder, without its own tools, and without the settings, the memory and the connectors
of the person at this computer. The public server is its only MCP server. So the model
knows about Ankify only what the server tells every AI client: the tool names, the
tool descriptions, the instructions of the server and the skill.

Claude Code does not sign in itself. It gets the access token of a sign-in that the
test made through the browser. The sign-in of an AI client has its own journeys.

Claude Code saves a transcript of every conversation in `~/.claude/projects/`. The
tool calls are read from that file. Nothing asks the model to report them.

Every answer uses the Claude account of this computer.
"""

import asyncio
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL_BY_DEFAULT = "sonnet"
SECONDS_FOR_ONE_ANSWER = 180
# In the prices of the Claude API. An answer of these journeys costs a few cents. A
# model that calls tools in a loop is stopped at this amount.
MOST_US_DOLLARS_FOR_ONE_ANSWER = 1

_SERVER_NAME = "ankify"
# Claude Code puts this before the name of every tool of the server.
_START_OF_TOOL_NAMES = f"mcp__{_SERVER_NAME}__"
_SYSTEM_PROMPT = "You are a helpful assistant in a chat application."
# Claude Code gets only these variables of the environment. It needs them to find its
# program and the sign-in of the person. So a run that an AI coding agent starts
# inside its own Claude Code session works like a run in a terminal.
_ENVIRONMENT_VARIABLES = ("HOME", "PATH", "USER", "LANG")
_TRANSCRIPTS_DIRECTORY = Path.home() / ".claude" / "projects"
# The skill has more than 10,000 characters. The conversation file shows the start.
_CHARACTERS_OF_RESULT_IN_CONVERSATION_FILE = 400


@dataclass
class ToolCall:
    """A call of a tool of the public server."""

    # The name on the server, without what Claude Code puts before it.
    name: str
    arguments: dict[str, Any]
    result: str = ""
    failed: bool = False


@dataclass
class Answer:
    # What the app user reads.
    text: str
    # The calls that the model made before this answer, in their order.
    tool_calls: list[ToolCall]
    # What the answer costs in the prices of the Claude API.
    us_dollars: float

    def calls_of(self, tool: str) -> list[ToolCall]:
        return [call for call in self.tool_calls if call.name == tool]


class ClaudeCode:
    """One conversation of an app user with Claude Code.

    `configuration_file` is written here. It holds the access token.
    `conversation_file` gets the conversation in a form that a person can read.
    """

    def __init__(
        self,
        *,
        server_url: str,
        access_token: str,
        model: str,
        configuration_file: Path,
        conversation_file: Path,
    ) -> None:
        self._model = model
        self._configuration_file = configuration_file
        self._conversation_file = conversation_file
        self._session_id = str(uuid.uuid4())
        self._messages = 0
        self._transcript_lines_read = 0
        # Of all answers, in the prices of the Claude API.
        self.us_dollars = 0.0
        configuration = {
            "mcpServers": {
                _SERVER_NAME: {
                    "type": "http",
                    "url": f"{server_url}/mcp",
                    "headers": {"Authorization": f"Bearer {access_token}"},
                }
            }
        }
        configuration_file.write_text(json.dumps(configuration), encoding="utf-8")
        conversation_file.parent.mkdir(parents=True, exist_ok=True)
        conversation_file.write_text(
            f"# Conversation with Claude Code, model `{model}`\n\n", encoding="utf-8"
        )

    async def answer_to(self, message: str) -> Answer:
        """Sends a message of the app user and waits for the answer."""
        exit_code, output = await self._run(message)
        self._messages += 1
        answer = Answer(output, *self._read_new_lines_of_transcript())
        self.us_dollars += answer.us_dollars
        self._write_down(message, answer)
        if exit_code != 0:
            raise RuntimeError(
                f"Claude Code ended with the exit code {exit_code}: {output}"
            )
        return answer

    async def _run(self, message: str) -> tuple[int, str]:
        """Returns the exit code and what Claude Code printed."""
        conversation = (
            ["--resume", self._session_id]
            if self._messages
            else ["--session-id", self._session_id]
        )
        process = await asyncio.create_subprocess_exec(
            "claude",
            "--print",
            message,
            "--model",
            self._model,
            # Only the public server, and none of the MCP servers of the person.
            "--mcp-config",
            str(self._configuration_file),
            "--strict-mcp-config",
            # No tools of Claude Code itself: it cannot read files or run commands.
            "--tools",
            "",
            # Without this, every tool call would wait for a person who allows it.
            "--allowedTools",
            f"mcp__{_SERVER_NAME}",
            # No settings, hooks, plugins and instruction files of the person.
            "--setting-sources",
            "",
            # In place of the instructions for a coding agent.
            "--system-prompt",
            _SYSTEM_PROMPT,
            "--max-budget-usd",
            str(MOST_US_DOLLARS_FOR_ONE_ANSWER),
            *conversation,
            cwd=_empty_folder(),
            env={
                name: os.environ[name]
                for name in _ENVIRONMENT_VARIABLES
                if name in os.environ
            },
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(SECONDS_FOR_ONE_ANSWER):
                printed, errors = await process.communicate()
        except TimeoutError:
            process.kill()
            await process.wait()
            raise RuntimeError(
                f"Claude Code did not answer in {SECONDS_FOR_ONE_ANSWER} seconds"
            ) from None
        output = printed.decode(errors="replace").strip()
        if process.returncode != 0:
            output = f"{output}\n{errors.decode(errors='replace')}".strip()
        return process.returncode, output

    def transcript_file(self) -> Path | None:
        """The file where Claude Code saved this conversation. It contains the email
        address of the Claude account. `None` when Claude Code saved nothing."""
        files = list(_TRANSCRIPTS_DIRECTORY.glob(f"*/{self._session_id}.jsonl"))
        return files[0] if files else None

    def remove_transcript(self) -> None:
        transcript = self.transcript_file()
        if transcript is not None:
            transcript.unlink()

    def conversation_text(self) -> str:
        return self._conversation_file.read_text(encoding="utf-8")

    def _read_new_lines_of_transcript(self) -> tuple[list[ToolCall], float]:
        """Returns the tool calls and the cost in the lines of the transcript that
        were not read yet."""
        transcript = self.transcript_file()
        if transcript is None:
            return [], 0.0
        lines = transcript.read_text(encoding="utf-8").splitlines()
        new_lines = lines[self._transcript_lines_read :]
        self._transcript_lines_read = len(lines)
        # By the ID that the model gave to the call.
        calls: dict[str, ToolCall] = {}
        us_dollars = 0.0
        for line in new_lines:
            entry = json.loads(line)
            if entry.get("type") == "cost-state":
                # Claude Code writes one such line at the end of each run.
                us_dollars += entry["totalCostUSD"]
            # The transcript has many other kinds of lines. A message of the model
            # holds its tool calls, and a message of the user holds their results.
            if entry.get("type") not in ("assistant", "user"):
                continue
            content = entry["message"]["content"]
            if isinstance(content, str):
                continue
            for part in content:
                if part["type"] == "tool_use":
                    calls[part["id"]] = ToolCall(
                        name=part["name"].removeprefix(_START_OF_TOOL_NAMES),
                        arguments=part["input"],
                    )
                elif part["type"] == "tool_result" and part["tool_use_id"] in calls:
                    call = calls[part["tool_use_id"]]
                    call.result = _text_of(part["content"])
                    call.failed = bool(part.get("is_error"))
        return list(calls.values()), us_dollars

    def _write_down(self, message: str, answer: Answer) -> None:
        parts = [f"## App user\n\n{message}\n"]
        for call in answer.tool_calls:
            arguments = json.dumps(call.arguments, ensure_ascii=False, indent=2)
            result = call.result
            if len(result) > _CHARACTERS_OF_RESULT_IN_CONVERSATION_FILE:
                result = (
                    result[:_CHARACTERS_OF_RESULT_IN_CONVERSATION_FILE]
                    + f"\n… ({len(call.result)} characters in all)"
                )
            parts.append(
                f"## Tool call: {call.name}\n\n{arguments}\n\n"
                f"{'Error' if call.failed else 'Result'}:\n\n{result}\n"
            )
        parts.append(
            f"## Claude Code\n\n{answer.text}\n\n"
            f"({answer.us_dollars:.4f} US dollars in the prices of the Claude API)\n"
        )
        with self._conversation_file.open("a", encoding="utf-8") as file:
            file.write("\n".join(parts) + "\n")


def _text_of(tool_result: str | list[dict[str, Any]]) -> str:
    if isinstance(tool_result, str):
        return tool_result
    return "\n".join(part["text"] for part in tool_result if part["type"] == "text")


def _empty_folder() -> Path:
    """The folder where Claude Code runs. All conversations use the same one, so
    Claude Code keeps only one folder for their transcripts."""
    folder = Path(tempfile.gettempdir()) / "ankify-live-tests-ai-client"
    folder.mkdir(exist_ok=True)
    if any(folder.iterdir()):
        raise RuntimeError(
            f"{folder} must be empty: the model must not get anything from files"
        )
    return folder
