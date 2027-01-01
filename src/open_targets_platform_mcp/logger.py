"""Platform-neutral structured logging for observed HTTP and RPC events.

Request middleware produces a flat dict of directly observed values. Full
per-event templates are compiled into Pydantic data classes that build the
single-line JSON output.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Self, cast

from pydantic import BaseModel, ConfigDict, create_model

_PLACEHOLDER = re.compile(r"\$\{([^{}]+)\}")


def _env(name: str) -> str:
    return os.environ.get(name, "")


def _text_field(data: Mapping[str, object], name: str) -> str:
    value = data.get(name)
    return "" if value is None else str(value)


class StructuredRecord(BaseModel):
    """Base Pydantic data class for compiled templates."""

    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())

    def __init__(self, **data: object) -> None:
        """Allow direct record construction with template-defined keys."""
        super().__init__(**data)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        """Instantiate this record class from a flat payload mapping."""
        return cls(**data)


@dataclass(frozen=True, slots=True)
class _Placeholder:
    name: str
    is_env: bool


def _parse_placeholder(name: str) -> _Placeholder:
    if name.startswith("env:"):
        return _Placeholder(name=name.removeprefix("env:"), is_env=True)
    return _Placeholder(name=name, is_env=False)


def _split_template(template: str) -> tuple[str | _Placeholder, ...] | None:
    parts: list[str | _Placeholder] = []
    cursor = 0
    for match in _PLACEHOLDER.finditer(template):
        if match.start() > cursor:
            parts.append(template[cursor : match.start()])
        parts.append(_parse_placeholder(match.group(1)))
        cursor = match.end()
    if not parts:
        return None
    if cursor < len(template):
        parts.append(template[cursor:])
    return tuple(parts)


@dataclass(frozen=True, slots=True)
class _ExactNode:
    placeholder: _Placeholder


@dataclass(frozen=True, slots=True)
class _TextNode:
    parts: tuple[str | _Placeholder, ...]


@dataclass(frozen=True, slots=True)
class _LiteralNode:
    value: object


@dataclass(frozen=True, slots=True)
class _ObjectNode:
    record_class: type[StructuredRecord]


@dataclass(frozen=True, slots=True)
class _ListNode:
    items: tuple[_Node, ...]
    annotation: object


_Node = _ExactNode | _TextNode | _LiteralNode | _ObjectNode | _ListNode


def _literal_annotation(value: object) -> object:
    if value is None:
        return type(None)
    if isinstance(value, bool | int | float | str):
        return type(value)
    return object


def _annotation(node: _Node) -> object:
    if isinstance(node, _ExactNode):
        return str if node.placeholder.is_env else object
    if isinstance(node, _TextNode):
        return str
    if isinstance(node, _LiteralNode):
        return _literal_annotation(node.value)
    if isinstance(node, _ObjectNode):
        return node.record_class
    return node.annotation


def _field_default(node: _Node) -> object:
    if isinstance(node, _LiteralNode):
        value = node.value
        if value is None or isinstance(value, bool | int | float | str):
            return value
    return None


def _list_annotation(items: tuple[_Node, ...]) -> object:
    if not items:
        return list[object]
    annotations = [_annotation(item) for item in items]
    first = annotations[0]
    if all(annotation == first for annotation in annotations):
        return list[cast("type[object]", first)]
    return list[object]


_ValueGetter = Callable[[Mapping[str, object]], object]
_FieldSetter = Callable[[Mapping[str, object], dict[str, object]], None]


def _constant_getter(value: object) -> _ValueGetter:
    def get(_data: Mapping[str, object]) -> object:
        return value

    return get


def _payload_getter(name: str) -> _ValueGetter:
    def get(data: Mapping[str, object]) -> object:
        return data.get(name)

    return get


def _env_getter(name: str) -> _ValueGetter:
    def get(_data: Mapping[str, object]) -> object:
        return _env(name)

    return get


def _text_getter(parts: tuple[str | _Placeholder, ...]) -> _ValueGetter:
    getters: list[Callable[[Mapping[str, object]], str]] = []
    for part in parts:
        if isinstance(part, str):
            getters.append(_constant_text_getter(part))
        elif part.is_env:
            getters.append(_env_text_getter(part.name))
        else:
            getters.append(_field_text_getter(part.name))

    def get(data: Mapping[str, object]) -> str:
        return "".join(getter(data) for getter in getters)

    return get


def _constant_text_getter(value: str) -> Callable[[Mapping[str, object]], str]:
    def get(_data: Mapping[str, object]) -> str:
        return value

    return get


def _env_text_getter(name: str) -> Callable[[Mapping[str, object]], str]:
    def get(_data: Mapping[str, object]) -> str:
        return _env(name)

    return get


def _field_text_getter(name: str) -> Callable[[Mapping[str, object]], str]:
    def get(data: Mapping[str, object]) -> str:
        return _text_field(data, name)

    return get


def _object_getter(record_class: type[StructuredRecord]) -> _ValueGetter:
    def get(data: Mapping[str, object]) -> object:
        return record_class.from_dict(data)

    return get


def _list_getter(items: tuple[_Node, ...]) -> _ValueGetter:
    getters = tuple(_value_getter(item) for item in items)

    def get(data: Mapping[str, object]) -> object:
        return [getter(data) for getter in getters]

    return get


def _value_getter(node: _Node) -> _ValueGetter:
    if isinstance(node, _ExactNode):
        if node.placeholder.is_env:
            return _env_getter(node.placeholder.name)
        return _payload_getter(node.placeholder.name)
    if isinstance(node, _TextNode):
        return _text_getter(node.parts)
    if isinstance(node, _LiteralNode):
        return _constant_getter(node.value)
    if isinstance(node, _ObjectNode):
        return _object_getter(node.record_class)
    return _list_getter(node.items)


def _field_setter(key: str, node: _Node) -> _FieldSetter:
    if isinstance(node, _ExactNode) and not node.placeholder.is_env:
        source = node.placeholder.name

        def set_exact(data: Mapping[str, object], kwargs: dict[str, object]) -> None:
            if source in data:
                kwargs[key] = data[source]

        return set_exact

    getter = _value_getter(node)

    def set_value(data: Mapping[str, object], kwargs: dict[str, object]) -> None:
        kwargs[key] = getter(data)

    return set_value


def _from_dict_method(setters: tuple[_FieldSetter, ...]) -> Callable[..., object]:
    def from_dict(cls: type[StructuredRecord], data: Mapping[str, object]) -> StructuredRecord:
        kwargs: dict[str, object] = {}
        for setter in setters:
            setter(data, kwargs)
        return cls(**kwargs)

    return from_dict


class _TemplateCompiler:
    """Compile template nodes into Pydantic record classes and getters."""

    def __init__(self, root_name: str) -> None:
        self._root_name = root_name
        self._counter = 0

    def compile(self, template: Mapping[str, object]) -> type[StructuredRecord]:
        """Generate the top-level record class and its nested classes."""
        nodes = {key: self._compile_node((key,), value) for key, value in template.items()}
        return self._build_record_class(self._root_name, nodes)

    def _build_record_class(self, name: str, nodes: Mapping[str, _Node]) -> type[StructuredRecord]:
        definitions = {key: (_annotation(node), _field_default(node)) for key, node in nodes.items()}
        create_record_model = cast("Callable[..., type[StructuredRecord]]", create_model)
        record_class = create_record_model(name, __base__=StructuredRecord, **definitions)
        setters = tuple(_field_setter(key, node) for key, node in nodes.items())
        type.__setattr__(record_class, "from_dict", classmethod(_from_dict_method(setters)))
        return record_class

    def _compile_node(self, path: tuple[str, ...], value: object) -> _Node:
        if isinstance(value, str):
            exact = _PLACEHOLDER.fullmatch(value)
            if exact is not None:
                return _ExactNode(_parse_placeholder(exact.group(1)))
            parts = _split_template(value)
            if parts is not None:
                return _TextNode(parts)
            return _LiteralNode(value)
        if isinstance(value, dict):
            raw = cast("dict[object, object]", value)
            children: dict[str, _Node] = {}
            for raw_key, child in raw.items():
                if not isinstance(raw_key, str):
                    message = "template object keys must be strings"
                    raise TypeError(message)
                children[raw_key] = self._compile_node((*path, raw_key), child)
            record_class = self._build_record_class(self._nested_name(path), children)
            return _ObjectNode(record_class=record_class)
        if isinstance(value, list):
            items = tuple(
                self._compile_node((*path, f"item_{index}"), item)
                for index, item in enumerate(cast("list[object]", value))
            )
            return _ListNode(items=items, annotation=_list_annotation(items))
        return _LiteralNode(value)

    def _nested_name(self, path: tuple[str, ...]) -> str:
        sanitized = "_".join(re.sub(r"\W", "_", part) for part in path)
        name = f"{self._root_name}_{sanitized}_{self._counter}"
        self._counter += 1
        return name


def compile_template(
    template: Mapping[str, object],
    *,
    name: str = "CompiledLogRecord",
) -> type[StructuredRecord]:
    """Compile a full template mapping into a recursive Pydantic class."""
    return _TemplateCompiler(name).compile(template)


def _require_template(value: object, name: str) -> type[StructuredRecord]:
    if not isinstance(value, type) or not issubclass(value, StructuredRecord):
        message = f"{name} must be a compiled template record class"
        raise TypeError(message)
    return value


class JsonEncoder:
    """Platform-neutral, single-line JSON with compiled record classes."""

    def __init__(
        self,
        *,
        http_template: type[StructuredRecord],
        rpc_template: type[StructuredRecord],
    ) -> None:
        """Store compiled HTTP and RPC record classes."""
        self.http_template = _require_template(http_template, "http_template")
        self.rpc_template = _require_template(rpc_template, "rpc_template")

    def encode(self, payload: Mapping[str, object]) -> str:
        """Instantiate the event's record class and encode it as JSON."""
        event = payload.get("event")
        if event == "http":
            record_class = self.http_template
        elif event == "rpc":
            record_class = self.rpc_template
        else:
            message = "log payload must include event 'http' or 'rpc'"
            raise ValueError(message)
        record_instance = record_class.from_dict(payload)
        return json.dumps(record_instance.model_dump(exclude_unset=True), default=str)


class StructuredFormatter(logging.Formatter):
    """Format dict payload messages with the configured encoder."""

    def __init__(self, encoder: JsonEncoder) -> None:
        """Store the encoder used to serialize structured records."""
        super().__init__()
        self.encoder = encoder

    def format(self, record: logging.LogRecord) -> str:
        """Encode a dict message, or delegate plain records."""
        message: object = record.msg
        if isinstance(message, dict):
            payload = cast("Mapping[str, object]", message)
            return self.encoder.encode(payload)
        return super().format(record)


class StructuredStreamHandler(logging.StreamHandler):  # pyright: ignore[reportMissingTypeArgument]
    """Stream handler that identifies the package-installed stdout handler."""
