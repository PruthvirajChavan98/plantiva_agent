"""Unit tests for `app.agents.tools._toon`."""

from __future__ import annotations

from app.agents.tools._toon import to_toon_table


class TestToonTable:
    def test_empty_list_emits_header_with_zero_count(self) -> None:
        assert to_toon_table([], name="products") == "products[0]{}:"

    def test_empty_list_with_explicit_fields(self) -> None:
        result = to_toon_table([], name="products", fields=["name", "price"])
        assert result == "products[0]{name,price}:"

    def test_single_row_table(self) -> None:
        result = to_toon_table(
            [{"id": "BAS-1", "name": "Basil", "price": "40"}],
            name="products",
        )
        assert result == "products[1]{id,name,price}:\n  BAS-1,Basil,40"

    def test_multiple_rows_share_one_header(self) -> None:
        result = to_toon_table(
            [
                {"name": "Basil", "price": "40"},
                {"name": "Spinach", "price": "45"},
            ],
            name="products",
        )
        lines = result.split("\n")
        assert lines[0] == "products[2]{name,price}:"
        assert lines[1] == "  Basil,40"
        assert lines[2] == "  Spinach,45"

    def test_bool_values_rendered_lowercase(self) -> None:
        result = to_toon_table(
            [{"name": "Basil", "in_stock": True}, {"name": "Kale", "in_stock": False}],
            name="products",
        )
        assert "Basil,true" in result
        assert "Kale,false" in result

    def test_none_becomes_empty_cell(self) -> None:
        result = to_toon_table(
            [{"name": "Basil", "note": None}],
            name="products",
        )
        assert result.endswith("  Basil,")

    def test_value_with_comma_is_quoted(self) -> None:
        result = to_toon_table(
            [{"name": "Herbs, mixed", "price": "60"}],
            name="products",
        )
        assert '"Herbs, mixed"' in result

    def test_value_with_embedded_quote_is_escaped(self) -> None:
        result = to_toon_table(
            [{"name": 'Chef\'s "special"', "price": "80"}],
            name="products",
        )
        # "" is the RFC 4180 way to embed a double-quote inside a quoted string
        assert '"Chef\'s ""special"""' in result

    def test_newline_value_is_quoted(self) -> None:
        result = to_toon_table(
            [{"name": "line1\nline2", "price": "10"}],
            name="products",
        )
        assert '"line1\nline2"' in result

    def test_explicit_fields_control_column_order(self) -> None:
        result = to_toon_table(
            [{"a": "1", "b": "2", "c": "3"}],
            name="t",
            fields=["c", "a"],
        )
        assert result == "t[1]{c,a}:\n  3,1"

    def test_explicit_fields_drops_unspecified_keys(self) -> None:
        result = to_toon_table(
            [{"name": "Basil", "id": "X", "price": "40"}],
            name="products",
            fields=["name", "price"],
        )
        # `id` is dropped entirely
        assert result == "products[1]{name,price}:\n  Basil,40"

    def test_missing_key_on_row_becomes_empty(self) -> None:
        result = to_toon_table(
            [{"name": "Basil"}, {"name": "Spinach", "price": "45"}],
            name="products",
            fields=["name", "price"],
        )
        # First row has no 'price' → empty cell
        assert "  Basil," in result
        assert "  Spinach,45" in result

    def test_fewer_tokens_than_json_for_uniform_rows(self) -> None:
        """Sanity check — the whole point. TOON beats JSON on char count
        for any uniform array > 1 row; per-token savings scale with count.
        """
        import json

        rows = [
            {"id": f"X{i}", "name": "Basil", "unit": "bunch", "price": "40", "in_stock": True}
            for i in range(25)
        ]
        toon = to_toon_table(rows, name="products")
        json_payload = json.dumps(rows, separators=(",", ":"))
        # TOON is materially shorter — aim for > 30 % reduction on this shape
        assert len(toon) < len(json_payload) * 0.7
