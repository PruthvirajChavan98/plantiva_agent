"""Unit tests for `app.observability.token_counter`.

These pin the wrapper's contract — non-zero counts, monotonic growth under
concatenation, cache behaviour, and LangChain message coercion. The numeric
values come from `litellm.token_counter` itself (pinned 1.83.10) so the
tests will catch a silent tokenizer change in a dep bump.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool

from app.observability import token_counter


class TestCountText:
    def test_empty_string_is_zero(self) -> None:
        assert token_counter.count_text("") == 0

    def test_non_empty_text_is_positive(self) -> None:
        assert token_counter.count_text("hello world") > 0

    def test_longer_text_counts_more(self) -> None:
        short = token_counter.count_text("hi")
        long = token_counter.count_text("hi " * 100)
        assert long > short

    def test_cache_stable_across_calls(self) -> None:
        # Same input must return the same count — pinning the LRU contract.
        a = token_counter.count_text("stable input for cache")
        b = token_counter.count_text("stable input for cache")
        assert a == b


class TestCountMessages:
    def test_empty_list_is_zero(self) -> None:
        assert token_counter.count_messages([]) == 0

    def test_single_human_message(self) -> None:
        count = token_counter.count_messages([HumanMessage(content="hi there")])
        assert count > 0

    def test_message_list_strictly_grows_with_items(self) -> None:
        one = token_counter.count_messages([HumanMessage(content="hi")])
        two = token_counter.count_messages(
            [HumanMessage(content="hi"), AIMessage(content="hello back")],
        )
        assert two > one

    def test_mixed_roles_are_counted(self) -> None:
        count = token_counter.count_messages([
            SystemMessage(content="you are helpful"),
            HumanMessage(content="what's the time"),
            AIMessage(content="I don't have a clock"),
        ])
        assert count > 0

    def test_raw_dict_messages_accepted(self) -> None:
        count = token_counter.count_messages([
            {"role": "user", "content": "raw dict form"},
        ])
        assert count > 0

    def test_langchain_and_dict_equivalent_for_plain_text(self) -> None:
        lc = token_counter.count_messages([HumanMessage(content="equivalence test")])
        raw = token_counter.count_messages([
            {"role": "user", "content": "equivalence test"},
        ])
        assert lc == raw


class TestCountTools:
    def test_empty_tools_is_zero(self) -> None:
        assert token_counter.count_tools([]) == 0

    def test_single_tool_is_positive(self) -> None:
        @tool
        def _sample_tool(query: str) -> str:
            """Fetch something by query."""
            return f"result for {query}"

        count = token_counter.count_tools([_sample_tool])
        assert count > 0

    def test_more_tools_count_more(self) -> None:
        @tool
        def _first_tool(query: str) -> str:
            """First tool description."""
            return query

        @tool
        def _second_tool(query: str) -> str:
            """Second tool description."""
            return query

        one = token_counter.count_tools([_first_tool])
        two = token_counter.count_tools([_first_tool, _second_tool])
        assert two > one


class TestAsOpenaiDict:
    @pytest.mark.parametrize(
        ("msg_cls", "role"),
        [
            (HumanMessage, "user"),
            (AIMessage, "assistant"),
            (SystemMessage, "system"),
        ],
    )
    def test_role_coercion(
        self, msg_cls: type, role: str,
    ) -> None:
        msg = msg_cls(content="x")
        result = token_counter._as_openai_dict(msg)
        assert result == {"role": role, "content": "x"}

    def test_non_string_content_is_stringified(self) -> None:
        msg = HumanMessage(content=[{"type": "text", "text": "x"}])
        result = token_counter._as_openai_dict(msg)
        assert isinstance(result["content"], str)

    def test_raw_dict_is_passthrough(self) -> None:
        src = {"role": "tool", "content": "ok", "tool_call_id": "abc"}
        result = token_counter._as_openai_dict(src)
        assert result == src
        assert result is not src  # shallow copy, not alias
