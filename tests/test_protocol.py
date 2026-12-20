from __future__ import annotations

import json

import pytest

from nornir_arista_eos import CommandResult, EosCommandError, EosResponseError
from nornir_arista_eos._protocol import build_request, parse_response


def reply(**payload: object) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": "req-1", **payload}).encode()


class TestBuildRequest:
    def test_runcmds_body(self):
        body = build_request(
            ["show version"], output_format="json", request_id="req-1", enable=False, enable_secret=None
        )
        assert body == {
            "jsonrpc": "2.0",
            "method": "runCmds",
            "params": {"version": 1, "cmds": ["show version"], "format": "json"},
            "id": "req-1",
        }

    def test_enable_without_secret(self):
        body = build_request(["show run"], output_format="text", request_id="r", enable=True, enable_secret=None)
        assert body["params"]["cmds"] == ["enable", "show run"]

    def test_enable_with_secret(self):
        body = build_request(["show run"], output_format="text", request_id="r", enable=True, enable_secret="pw")
        assert body["params"]["cmds"] == [{"cmd": "enable", "input": "pw"}, "show run"]


class TestParseResponse:
    def test_json_results(self):
        out = parse_response(
            reply(result=[{"version": "4.33.1F"}, {"hostname": "leaf1"}]),
            commands=["show version", "show hostname"],
            output_format="json",
            request_id="req-1",
            enable=False,
        )
        assert out == [
            CommandResult(command="show version", output_format="json", output={"version": "4.33.1F"}),
            CommandResult(command="show hostname", output_format="json", output={"hostname": "leaf1"}),
        ]

    def test_text_results_skip_enable(self):
        out = parse_response(
            reply(result=[{"output": ""}, {"output": "! running-config\n"}]),
            commands=["show running-config"],
            output_format="text",
            request_id="req-1",
            enable=True,
        )
        assert out == [CommandResult(command="show running-config", output_format="text", output="! running-config\n")]

    def test_text_result_without_output(self):
        with pytest.raises(EosResponseError, match="no text output"):
            parse_response(
                reply(result=[{}]), commands=["show clock"], output_format="text", request_id="req-1", enable=False
            )

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            (b"not json", "not valid JSON"),
            (b"[]", "not a JSON-RPC 2.0 message"),
            (json.dumps({"jsonrpc": "2.0", "id": "other", "result": [{}]}).encode(), "does not match"),
            (reply(result=[{}, {}]), "one result per command"),
            (reply(result={"a": 1}), "one result per command"),
            (reply(error="boom"), "invalid JSON-RPC error"),
        ],
    )
    def test_invalid_replies(self, body: bytes, message: str):
        with pytest.raises(EosResponseError, match=message):
            parse_response(body, commands=["show clock"], output_format="json", request_id="req-1", enable=False)

    def test_command_error_names_failed_command(self):
        body = reply(
            error={
                "code": 1002,
                "message": "CLI command 2 of 3 'show foo' failed: invalid command",
                "data": [{"version": "4.33.1F"}, {"errors": ["Invalid input (at token 1: 'foo')"]}],
            }
        )
        with pytest.raises(EosCommandError) as info:
            parse_response(
                body,
                commands=["show version", "show foo", "show clock"],
                output_format="json",
                request_id="req-1",
                enable=False,
            )
        error = info.value
        assert error.code == 1002
        assert error.failed_command == "show foo"
        assert error.errors == ["Invalid input (at token 1: 'foo')"]
        assert error.outputs == [{"version": "4.33.1F"}]
        assert "CLI command 2 of 3" in str(error)

    def test_command_error_offset_by_enable(self):
        body = reply(error={"code": 1002, "message": "failed", "data": [{}, {"errors": ["bad"]}]})
        with pytest.raises(EosCommandError) as info:
            parse_response(body, commands=["show foo"], output_format="json", request_id="req-1", enable=True)
        assert info.value.failed_command == "show foo"
        assert info.value.outputs == []

    def test_enable_rejected(self):
        body = reply(error={"code": 1005, "message": "enable failed", "data": [{"errors": ["Bad secret"]}]})
        with pytest.raises(EosCommandError) as info:
            parse_response(body, commands=["show run"], output_format="text", request_id="req-1", enable=True)
        assert info.value.failed_command == "enable"

    def test_error_without_data(self):
        body = reply(error={"code": 1000, "message": "general error"})
        with pytest.raises(EosCommandError) as info:
            parse_response(body, commands=["show run"], output_format="json", request_id="req-1", enable=False)
        assert info.value.failed_command is None
        assert info.value.errors == []
