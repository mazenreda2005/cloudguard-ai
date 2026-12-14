"""Syntax checks. Parsing only: nothing is evaluated, downloaded or executed."""

from io import StringIO
from typing import Any

import hcl2
import yaml


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys, which YAML parsers otherwise hide."""


def _construct_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in result:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        result[key] = loader.construct_object(value_node, deep=True)
    return result


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def syntax_error(path: str, text: str) -> str | None:
    """Return a short error if the file does not parse, or None if it does."""
    try:
        if path.endswith((".tf", ".tfvars")):
            hcl2.load(StringIO(text if text.endswith("\n") else text + "\n"))  # type: ignore[attr-defined]
        elif path.endswith((".yaml", ".yml")):
            for _ in yaml.load_all(text, Loader=_UniqueKeyLoader):
                pass
    except RecursionError:
        return "The file is nested too deeply."
    except Exception as exc:  # parser libraries raise many unrelated types
        return " ".join(str(exc).split())[:300] or type(exc).__name__
    return None
