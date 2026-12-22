"""Render the caller-facing description of a tool and its parameter variants."""

import functools
import inspect
from collections.abc import Callable
from typing import Annotated, Any, Union, cast, get_args, get_origin, get_type_hints

from fastmcp.tools.tool_transform import ArgTransformConfig, ToolTransformConfig
from pydantic.fields import FieldInfo
from uncalled_for import get_dependency_parameters


def without_parameter(func: Callable[..., Any], parameter: str, description: str) -> ToolTransformConfig:
    """Return the transform that hides *parameter* and rebuilds *description*.

    The description is rendered from the signature without the hidden
    parameter, so the argument list matches what the caller receives.

    Args:
        func: Tool function whose variant is described.
        parameter: Parameter name to hide from the published schema.
        description: Text to render in place of the tool's description.
    """
    return ToolTransformConfig(
        description=build_description(_clone_without_parameter(func, parameter), description),
        arguments={parameter: ArgTransformConfig(hide=True)},
    )


def _clone_without_parameter(func: Callable[..., Any], parameter: str) -> Callable[..., Any]:
    """Clone *func* with *parameter* removed from its signature."""
    sig = inspect.signature(func)

    parameters = list(sig.parameters.items())
    if parameter not in sig.parameters:
        msg = f"Parameter {parameter!r} not found in function {func.__name__!r} signature."
        raise ValueError(msg)
    new_sig = sig.replace(parameters=[param for name, param in parameters if name != parameter])

    # Keep coroutine functions async: FastMCP 4 runs sync tool functions in a
    # worker thread, which would add a pointless thread hop per call here.
    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: object, **kwargs: object) -> object:
            kwargs.pop(parameter, None)
            return await func(*args, **kwargs)

        wrapper = async_wrapper
    else:

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            kwargs.pop(parameter, None)
            return func(*args, **kwargs)

        wrapper = sync_wrapper

    wrapper.__signature__ = new_sig  # type: ignore[attr-defined]
    return wrapper


def _render_type(tp: Any) -> str:
    """Render a type hint as a readable string, preserving generic arguments."""
    if tp is type(None):
        return "None"
    origin = get_origin(tp)
    if origin is not None:
        args = get_args(tp)
        origin_name = getattr(origin, "__name__", str(origin).replace("typing.", ""))
        if args:
            args_str = ", ".join(_render_type(a) for a in args)
            return f"{origin_name}[{args_str}]"
        return origin_name
    if isinstance(tp, type):
        return tp.__name__
    # Handles things like Union types expressed as X | Y in older runtimes
    return str(tp).replace("typing.", "")


def _build_line(arg_name: str | None, ann: type) -> str:
    # Unwrap Optional[Annotated[...]] — get_type_hints may return this form
    # when a parameter has a None default and the annotation uses `X | None`.
    if get_origin(ann) is Union:
        inner = [a for a in get_args(ann) if a is not type(None)]
        if len(inner) == 1 and get_origin(inner[0]) is Annotated:
            ann = inner[0]

    if get_origin(ann) is not Annotated:
        msg = "Must be Annotated[..., Field(...)]"
        raise TypeError(msg)

    args = get_args(ann)
    base_type = args[0]
    field = None
    fallback_description = None
    for meta in args[1:]:
        if isinstance(meta, FieldInfo):
            field = meta
            break
        if isinstance(meta, str) and fallback_description is None:
            fallback_description = meta
            break

    if field is None and fallback_description is None:
        msg = "No Field or str metadata found in Annotated"
        raise TypeError(msg)

    line = "    "
    if arg_name is not None:
        line = line + f"{arg_name} "
    line = line + f"({_render_type(base_type)})"
    if field is not None:
        extra = field.description or ""
        examples = field.examples or []
        if examples and len(examples) > 0:
            extra = f"{extra} (examples: {', '.join(map(str, examples))})"
    else:
        extra = fallback_description or ""
    if extra:
        line = f"{line}: {extra}"

    return line


def build_description(func: Callable[..., Any], main_text: str | None) -> str:
    """Build a description of a tool.

    The description is built from the function's signature and type
    annotations, which must use Annotated metadata for all parameters and the
    return type. Field(...) is preferred, with a string metadata fallback.
    Parameters whose values FastMCP injects as dependencies are omitted.
    """
    sig = inspect.signature(func)
    hints = get_type_hints(func, include_extras=True)
    injected = set(get_dependency_parameters(func))

    main_text = main_text or sig.__doc__
    lines = [main_text.strip()] if main_text else []
    lines.append("")

    # Args
    lines.append("Args:")
    for name in sig.parameters:
        if name in {"self", "cls"}:
            continue
        if name in injected:
            continue

        line = _build_line(name, hints[name])
        lines.append(line)

    # Return
    ret_ann = cast("type", hints.get("return"))
    line = _build_line(None, ret_ann)

    lines.append("")
    lines.append("Returns:")
    lines.append(line)

    return "\n".join(lines)
