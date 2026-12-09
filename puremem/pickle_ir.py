"""Lossless Python 2 Pickle (Protocol 2) IR decoder and encoder.

Ren'Py 6.99 (used by DDLC / Monika After Story) runs on Python 2.7 and stores
`persistent` as zlib-compressed Pickle Protocol 2. Standard Python 3
`pickle.loads`/`dumps` cannot safely load missing submod classes and silently
mutates Python 2 `str` (bytes) vs `unicode` types on re-serialization.

This module decodes a Pickle Protocol 0-2 byte stream into an explicit,
code-execution-free Intermediate Representation (IR) that distinguishes
`Py2Bytes`, `Py2Unicode`, `GlobalRef`, and `PickleObject`, and encodes the
modified IR back into 100% Python 2.7 compatible Protocol 2 bytes using
atomic writes and lean memo emission.
"""

from __future__ import annotations

import copy
import os
import pickletools
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any

_UNSET = object()
_MARK = object()
_MAX_ENCODE_DEPTH = 300


class InvalidPersistentError(ValueError):
    """Domain error raised when input is not a valid Ren'Py persistent / pickle payload."""


class Py2Bytes:
    """Represents a Python 2 `str` (raw byte string) in pickle."""

    __slots__ = ("data",)

    def __init__(self, data: bytes):
        if not isinstance(data, bytes):
            raise TypeError(f"Py2Bytes expects bytes, got {type(data).__name__}")
        self.data = data

    def as_text(self) -> str:
        """Decode as utf-8/latin1 for human-readable inspection."""
        try:
            return self.data.decode("utf-8")
        except UnicodeDecodeError:
            return self.data.decode("latin1")

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Py2Bytes) and self.data == other.data

    def __hash__(self) -> int:
        return hash(("Py2Bytes", self.data))

    def __repr__(self) -> str:
        return f"Py2Bytes({self.data!r})"


class Py2Unicode:
    """Represents a Python 2 `unicode` string in pickle."""

    __slots__ = ("text",)

    def __init__(self, text: str):
        if not isinstance(text, str):
            raise TypeError(f"Py2Unicode expects str, got {type(text).__name__}")
        self.text = text

    def as_text(self) -> str:
        return self.text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Py2Unicode) and self.text == other.text

    def __hash__(self) -> int:
        return hash(("Py2Unicode", self.text))

    def __repr__(self) -> str:
        return f"Py2Unicode({self.text!r})"


def as_str(val: Any) -> str | None:
    """Extract Python str from Py2Bytes, Py2Unicode, or str; otherwise None."""
    if isinstance(val, Py2Unicode):
        return val.text
    if isinstance(val, Py2Bytes):
        return val.as_text()
    if isinstance(val, str):
        return val
    return None


class GlobalRef:
    """Represents a pickle GLOBAL reference (module, name)."""

    __slots__ = ("module", "name")

    def __init__(self, module: str, name: str):
        self.module = module
        self.name = name

    @property
    def qualname(self) -> str:
        return f"{self.module}.{self.name}"

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, GlobalRef)
            and self.module == other.module
            and self.name == other.name
        )

    def __hash__(self) -> int:
        return hash(("GlobalRef", self.module, self.name))

    def __repr__(self) -> str:
        return f"GlobalRef({self.module!r}, {self.name!r})"


class PickleObject:
    """Represents a constructed object (NEWOBJ / REDUCE / INST / OBJ)."""

    __slots__ = (
        "kind",
        "callable_ref",
        "args",
        "state",
        "list_items",
        "dict_items",
        "build_before_items",
    )

    def __init__(
        self,
        kind: str,
        callable_ref: Any,
        args: Any,
        state: Any = _UNSET,
        list_items: list[Any] | None = None,
        dict_items: dict[Any, Any] | None = None,
        build_before_items: bool = True,
    ):
        self.kind = kind  # 'newobj' | 'reduce' | 'inst' | 'obj'
        self.callable_ref = callable_ref
        self.args = args
        self.state = state
        self.list_items: list[Any] = list_items if list_items is not None else []
        self.dict_items: dict[Any, Any] = dict_items if dict_items is not None else {}
        self.build_before_items = build_before_items

    @property
    def qualname(self) -> str:
        if isinstance(self.callable_ref, GlobalRef):
            return self.callable_ref.qualname
        return repr(self.callable_ref)

    @property
    def has_state(self) -> bool:
        return self.state is not _UNSET

    def __deepcopy__(self, memo: dict[int, Any]) -> "PickleObject":
        cls = self.__class__
        dup = cls.__new__(cls)
        memo[id(self)] = dup
        dup.kind = self.kind
        dup.callable_ref = copy.deepcopy(self.callable_ref, memo)
        dup.args = copy.deepcopy(self.args, memo)
        dup.state = _UNSET if self.state is _UNSET else copy.deepcopy(self.state, memo)
        dup.list_items = copy.deepcopy(self.list_items, memo)
        dup.dict_items = copy.deepcopy(self.dict_items, memo)
        dup.build_before_items = self.build_before_items
        return dup

    def __repr__(self) -> str:
        return (
            f"PickleObject({self.kind}, {self.qualname}, "
            f"list={len(self.list_items)}, dict={len(self.dict_items)})"
        )


def decode_pickle(data: bytes) -> Any:
    """Decode a Pickle (Protocol 0-5) byte stream into IR without executing code."""
    if not data:
        raise InvalidPersistentError("Empty pickle stream; not a valid Ren'Py persistent file.")

    stack: list[Any] = []
    memo: dict[int, Any] = {}

    def pop_mark() -> list[Any]:
        for idx in range(len(stack) - 1, -1, -1):
            if stack[idx] is _MARK:
                items = stack[idx + 1 :]
                del stack[idx:]
                return items
        raise InvalidPersistentError("Malformed pickle stream: MARK not found on stack.")

    try:
        for op, arg, pos in pickletools.genops(data):
            name = op.name

            if name == "PROTO":
                if arg > 5:
                    raise InvalidPersistentError(
                        f"Unsupported pickle protocol {arg}; expected <= 5."
                    )
            elif name == "FRAME":
                pass
            elif name == "STOP":
                if not stack:
                    raise InvalidPersistentError("Malformed pickle stream: empty stack at STOP.")
                return stack.pop()

            # Primitives
            elif name == "NONE":
                stack.append(None)
            elif name == "NEWTRUE":
                stack.append(True)
            elif name == "NEWFALSE":
                stack.append(False)
            elif name in ("INT", "BININT", "BININT1", "BININT2", "LONG", "LONG1", "LONG4"):
                stack.append(arg)
            elif name in ("FLOAT", "BINFLOAT"):
                stack.append(arg)
            elif name in ("STRING", "BINSTRING", "SHORT_BINSTRING", "BINBYTES", "SHORT_BINBYTES", "BINBYTES8"):
                raw = arg.encode("latin1") if isinstance(arg, str) else bytes(arg)
                stack.append(Py2Bytes(raw))
            elif name in ("UNICODE", "BINUNICODE", "SHORT_BINUNICODE", "BINUNICODE8"):
                stack.append(Py2Unicode(arg))

            # Stack / Mark
            elif name == "MARK":
                stack.append(_MARK)
            elif name == "POP":
                stack.pop()
            elif name == "POP_MARK":
                pop_mark()
            elif name == "DUP":
                stack.append(stack[-1])

            # Memo
            elif name in ("PUT", "BINPUT", "LONG_BINPUT"):
                memo[arg] = stack[-1]
            elif name == "MEMOIZE":
                memo[len(memo)] = stack[-1]
            elif name in ("GET", "BINGET", "LONG_BINGET"):
                if arg not in memo:
                    raise InvalidPersistentError(
                        f"Corrupted or non-pickle stream: missing memo index {arg} at byte {pos}."
                    )
                stack.append(memo[arg])

            # Tuples
            elif name == "EMPTY_TUPLE":
                stack.append(())
            elif name == "TUPLE":
                stack.append(tuple(pop_mark()))
            elif name == "TUPLE1":
                a = stack.pop()
                stack.append((a,))
            elif name == "TUPLE2":
                b = stack.pop()
                a = stack.pop()
                stack.append((a, b))
            elif name == "TUPLE3":
                c = stack.pop()
                b = stack.pop()
                a = stack.pop()
                stack.append((a, b, c))

            # Lists
            elif name == "EMPTY_LIST":
                stack.append([])
            elif name == "LIST":
                stack.append(pop_mark())
            elif name == "APPEND":
                item = stack.pop()
                target = stack[-1]
                if isinstance(target, list):
                    target.append(item)
                elif isinstance(target, PickleObject):
                    target.list_items.append(item)
                else:
                    raise InvalidPersistentError(f"APPEND on unsupported target {type(target)} at {pos}.")
            elif name == "APPENDS":
                items = pop_mark()
                target = stack[-1]
                if isinstance(target, list):
                    target.extend(items)
                elif isinstance(target, PickleObject):
                    target.list_items.extend(items)
                else:
                    raise InvalidPersistentError(f"APPENDS on unsupported target {type(target)} at {pos}.")

            # Dicts
            elif name == "EMPTY_DICT":
                stack.append({})
            elif name == "DICT":
                items = pop_mark()
                if len(items) % 2 != 0:
                    raise InvalidPersistentError(f"Odd key/value count in DICT at {pos}.")
                d: dict[Any, Any] = {}
                for i in range(0, len(items), 2):
                    d[items[i]] = items[i + 1]
                stack.append(d)
            elif name == "SETITEM":
                val = stack.pop()
                key = stack.pop()
                target = stack[-1]
                if isinstance(target, dict):
                    target[key] = val
                elif isinstance(target, PickleObject):
                    target.dict_items[key] = val
                else:
                    raise InvalidPersistentError(f"SETITEM on unsupported target {type(target)} at {pos}.")
            elif name == "SETITEMS":
                items = pop_mark()
                if len(items) % 2 != 0:
                    raise InvalidPersistentError(f"Odd key/value count in SETITEMS at {pos}.")
                target = stack[-1]
                if isinstance(target, dict):
                    for i in range(0, len(items), 2):
                        target[items[i]] = items[i + 1]
                elif isinstance(target, PickleObject):
                    for i in range(0, len(items), 2):
                        target.dict_items[items[i]] = items[i + 1]
                else:
                    raise InvalidPersistentError(f"SETITEMS on unsupported target {type(target)} at {pos}.")

            # Sets (Protocol 4+) -> normalized into Protocol-2-compatible set/frozenset reduce IR
            elif name == "EMPTY_SET":
                stack.append(PickleObject("reduce", GlobalRef("__builtin__", "set"), ([],)))
            elif name == "ADDITEMS":
                items = pop_mark()
                target = stack[-1]
                if (
                    isinstance(target, PickleObject)
                    and target.kind == "reduce"
                    and isinstance(target.args, tuple)
                    and len(target.args) == 1
                    and isinstance(target.args[0], list)
                ):
                    target.args[0].extend(items)
                elif isinstance(target, PickleObject):
                    target.list_items.extend(items)
                else:
                    raise InvalidPersistentError(f"ADDITEMS on unsupported target {type(target)} at {pos}.")
            elif name == "FROZENSET":
                items = pop_mark()
                stack.append(PickleObject("reduce", GlobalRef("__builtin__", "frozenset"), (list(items),)))

            # Globals & Objects
            elif name == "GLOBAL":
                if " " not in arg:
                    raise InvalidPersistentError(f"Invalid GLOBAL operand {arg!r} at {pos}.")
                mod, cls_name = arg.split(" ", 1)
                stack.append(GlobalRef(mod, cls_name))
            elif name == "STACK_GLOBAL":
                cls_raw = stack.pop()
                mod_raw = stack.pop()
                mod_s = as_str(mod_raw)
                cls_s = as_str(cls_raw)
                if not mod_s or not cls_s:
                    raise InvalidPersistentError(f"Invalid STACK_GLOBAL operands ({mod_raw!r}, {cls_raw!r}) at {pos}.")
                stack.append(GlobalRef(mod_s, cls_s))
            elif name == "REDUCE":
                args = stack.pop()
                func = stack.pop()
                stack.append(PickleObject("reduce", func, args))
            elif name == "NEWOBJ":
                args = stack.pop()
                cls = stack.pop()
                stack.append(PickleObject("newobj", cls, args))
            elif name == "NEWOBJ_EX":
                kwargs = stack.pop()
                args = stack.pop()
                cls = stack.pop()
                if kwargs:
                    raise InvalidPersistentError(f"NEWOBJ_EX with non-empty kwargs unsupported at {pos}.")
                stack.append(PickleObject("newobj", cls, args))
            elif name == "INST":
                args = tuple(pop_mark())
                mod, cls_name = arg.split(" ", 1)
                stack.append(PickleObject("inst", GlobalRef(mod, cls_name), args))
            elif name == "OBJ":
                items = pop_mark()
                if not items:
                    raise InvalidPersistentError(f"Empty OBJ stack at {pos}.")
                cls = items[0]
                args = tuple(items[1:])
                stack.append(PickleObject("obj", cls, args))
            elif name == "BUILD":
                state = stack.pop()
                target = stack[-1]
                if isinstance(target, PickleObject):
                    if target.list_items or target.dict_items:
                        target.build_before_items = False
                    target.state = state
                else:
                    raise InvalidPersistentError(f"BUILD on unsupported target {type(target)} at {pos}.")
            elif name == "PERSID":
                stack.append(PickleObject("persid", GlobalRef("__pickle__", "PERSID"), (arg,)))
            elif name == "BINPERSID":
                pid = stack.pop()
                stack.append(PickleObject("binpersid", GlobalRef("__pickle__", "BINPERSID"), (pid,)))
            else:
                raise InvalidPersistentError(f"Unsupported pickle opcode {name!r} at pos {pos}.")
    except InvalidPersistentError:
        raise
    except (IndexError, KeyError, struct.error, UnicodeDecodeError, ValueError, TypeError) as exc:
        raise InvalidPersistentError(f"Not a valid Ren'Py pickle stream: {exc}") from exc
    except RecursionError as exc:
        raise InvalidPersistentError("Pickle object graph exceeds safe nesting depth.") from exc

    raise InvalidPersistentError("Pickle stream ended prematurely without STOP opcode.")


def _find_shared_ids(root: Any) -> set[int]:
    """Iteratively detect object IDs referenced more than once (shared or cyclic)."""
    seen: set[int] = set()
    shared: set[int] = set()
    stack: list[Any] = [root]

    while stack:
        node = stack.pop()
        if node is None or isinstance(node, (bool, int, float)):
            continue
        nid = id(node)
        if nid in seen:
            shared.add(nid)
            continue
        seen.add(nid)

        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, dict):
            for k, v in node.items():
                stack.append(k)
                stack.append(v)
        elif isinstance(node, PickleObject):
            stack.append(node.callable_ref)
            stack.append(node.args)
            if node.has_state:
                stack.append(node.state)
            stack.extend(node.list_items)
            for k, v in node.dict_items.items():
                stack.append(k)
                stack.append(v)
    return shared


class _Protocol2Encoder:
    """Encodes IR back into Python 2.7 compatible Pickle Protocol 2 bytes with lean memo."""

    def __init__(self, shared_ids: set[int]) -> None:
        self.buf = bytearray()
        self.shared_ids = shared_ids
        self.memo: dict[int, int] = {}
        self.global_memo: dict[GlobalRef, int] = {}
        self._keepalive: list[Any] = []

    def encode(self, root: Any) -> bytes:
        self.buf.extend(b"\x80\x02")  # PROTO 2
        try:
            self._write(root, depth=0)
        except RecursionError as exc:
            raise InvalidPersistentError("IR nesting depth exceeds Python recursion limit.") from exc
        self.buf.append(ord("."))  # STOP
        return bytes(self.buf)

    def _put(self, obj: Any) -> int:
        obj_id = id(obj)
        idx = len(self.memo)
        self.memo[obj_id] = idx
        self._keepalive.append(obj)
        if idx < 256:
            self.buf.append(ord("q"))  # BINPUT
            self.buf.append(idx)
        else:
            self.buf.append(ord("r"))  # LONG_BINPUT
            self.buf.extend(struct.pack("<I", idx))
        return idx

    def _get(self, idx: int) -> None:
        if idx < 256:
            self.buf.append(ord("h"))  # BINGET
            self.buf.append(idx)
        else:
            self.buf.append(ord("j"))  # LONG_BINGET
            self.buf.extend(struct.pack("<I", idx))

    def _maybe_put(self, obj: Any) -> None:
        if id(obj) in self.shared_ids:
            self._put(obj)

    def _write(self, obj: Any, depth: int) -> None:
        if depth > _MAX_ENCODE_DEPTH:
            raise InvalidPersistentError(
                f"Object nesting depth exceeds safe limit ({_MAX_ENCODE_DEPTH})."
            )
        if obj is None:
            self.buf.append(ord("N"))  # NONE
            return
        if isinstance(obj, bool):
            self.buf.append(0x88 if obj else 0x89)  # NEWTRUE / NEWFALSE
            return
        if isinstance(obj, int):
            self._write_int(obj)
            return
        if isinstance(obj, float):
            self.buf.append(ord("G"))  # BINFLOAT
            self.buf.extend(struct.pack(">d", obj))
            return

        obj_id = id(obj)
        if obj_id in self.memo:
            self._get(self.memo[obj_id])
            return

        if isinstance(obj, Py2Bytes):
            self._write_py2bytes(obj)
        elif isinstance(obj, Py2Unicode):
            self._write_py2unicode(obj)
        elif isinstance(obj, str):
            self._write_py2unicode(Py2Unicode(obj))
        elif isinstance(obj, bytes):
            self._write_py2bytes(Py2Bytes(obj))
        elif isinstance(obj, GlobalRef):
            if obj in self.global_memo:
                self._get(self.global_memo[obj])
                return
            self.buf.append(ord("c"))  # GLOBAL
            self.buf.extend(obj.module.encode("ascii"))
            self.buf.append(ord("\n"))
            self.buf.extend(obj.name.encode("ascii"))
            self.buf.append(ord("\n"))
            idx = self._put(obj)
            self.global_memo[obj] = idx
        elif isinstance(obj, tuple):
            self._write_tuple(obj, depth)
        elif isinstance(obj, list):
            self._write_list(obj, depth)
        elif isinstance(obj, dict):
            self._write_dict(obj, depth)
        elif isinstance(obj, PickleObject):
            self._write_object(obj, depth)
        else:
            raise TypeError(f"Cannot encode IR node of type {type(obj).__name__}: {obj!r}")

    def _write_int(self, val: int) -> None:
        if 0 <= val <= 0xFF:
            self.buf.append(ord("K"))  # BININT1
            self.buf.append(val)
        elif 0 <= val <= 0xFFFF:
            self.buf.append(ord("M"))  # BININT2
            self.buf.extend(struct.pack("<H", val))
        elif -0x80000000 <= val <= 0x7FFFFFFF:
            self.buf.append(ord("J"))  # BININT
            self.buf.extend(struct.pack("<i", val))
        else:
            nbytes = (val.bit_length() // 8) + 1
            raw = val.to_bytes(nbytes, byteorder="little", signed=True)
            if len(raw) < 256:
                self.buf.append(0x8A)  # LONG1
                self.buf.append(len(raw))
                self.buf.extend(raw)
            else:
                self.buf.append(0x8B)  # LONG4
                self.buf.extend(struct.pack("<i", len(raw)))
                self.buf.extend(raw)

    def _write_py2bytes(self, obj: Py2Bytes) -> None:
        raw = obj.data
        n = len(raw)
        if n < 256:
            self.buf.append(ord("U"))  # SHORT_BINSTRING
            self.buf.append(n)
            self.buf.extend(raw)
        else:
            self.buf.append(ord("T"))  # BINSTRING
            self.buf.extend(struct.pack("<i", n))
            self.buf.extend(raw)
        self._maybe_put(obj)

    def _write_py2unicode(self, obj: Py2Unicode) -> None:
        raw = obj.text.encode("utf-8")
        self.buf.append(ord("X"))  # BINUNICODE
        self.buf.extend(struct.pack("<I", len(raw)))
        self.buf.extend(raw)
        self._maybe_put(obj)

    def _write_tuple(self, obj: tuple[Any, ...], depth: int) -> None:
        n = len(obj)
        if n == 0:
            self.buf.append(ord(")"))  # EMPTY_TUPLE
            return
        nxt = depth + 1
        if n == 1:
            self._write(obj[0], nxt)
            self.buf.append(0x85)  # TUPLE1
        elif n == 2:
            self._write(obj[0], nxt)
            self._write(obj[1], nxt)
            self.buf.append(0x86)  # TUPLE2
        elif n == 3:
            self._write(obj[0], nxt)
            self._write(obj[1], nxt)
            self._write(obj[2], nxt)
            self.buf.append(0x87)  # TUPLE3
        else:
            self.buf.append(ord("("))  # MARK
            for item in obj:
                self._write(item, nxt)
            self.buf.append(ord("t"))  # TUPLE
        # Only memoize tuples that are actually shared (eliminates redundant BINPUT bloat)
        self._maybe_put(obj)

    def _write_list(self, obj: list[Any], depth: int) -> None:
        self.buf.append(ord("]"))  # EMPTY_LIST
        self._maybe_put(obj)
        self._write_appends(obj, depth + 1)

    def _write_appends(self, items: list[Any], depth: int) -> None:
        if not items:
            return
        if len(items) == 1:
            self._write(items[0], depth)
            self.buf.append(ord("a"))  # APPEND
        else:
            self.buf.append(ord("("))  # MARK
            for item in items:
                self._write(item, depth)
            self.buf.append(ord("e"))  # APPENDS

    def _write_dict(self, obj: dict[Any, Any], depth: int) -> None:
        self.buf.append(ord("}"))  # EMPTY_DICT
        self._maybe_put(obj)
        self._write_setitems(obj, depth + 1)

    def _write_setitems(self, items: dict[Any, Any], depth: int) -> None:
        if not items:
            return
        if len(items) == 1:
            k, v = next(iter(items.items()))
            self._write(k, depth)
            self._write(v, depth)
            self.buf.append(ord("s"))  # SETITEM
        else:
            self.buf.append(ord("("))  # MARK
            for k, v in items.items():
                self._write(k, depth)
                self._write(v, depth)
            self.buf.append(ord("u"))  # SETITEMS

    def _write_object(self, obj: PickleObject, depth: int) -> None:
        nxt = depth + 1
        if obj.kind == "newobj":
            self._write(obj.callable_ref, nxt)
            self._write(obj.args, nxt)
            self.buf.append(0x81)  # NEWOBJ
        elif obj.kind == "reduce":
            self._write(obj.callable_ref, nxt)
            self._write(obj.args, nxt)
            self.buf.append(ord("R"))  # REDUCE
        elif obj.kind == "inst":
            assert isinstance(obj.callable_ref, GlobalRef)
            self.buf.append(ord("("))  # MARK
            for a in obj.args:
                self._write(a, nxt)
            self.buf.append(ord("i"))  # INST
            self.buf.extend(obj.callable_ref.module.encode("ascii"))
            self.buf.append(ord("\n"))
            self.buf.extend(obj.callable_ref.name.encode("ascii"))
            self.buf.append(ord("\n"))
        elif obj.kind == "obj":
            self.buf.append(ord("("))  # MARK
            self._write(obj.callable_ref, nxt)
            for a in obj.args:
                self._write(a, nxt)
            self.buf.append(ord("o"))  # OBJ
        else:
            raise ValueError(f"Unknown PickleObject kind: {obj.kind}")

        self._maybe_put(obj)

        if obj.build_before_items:
            if obj.has_state:
                self._write(obj.state, nxt)
                self.buf.append(ord("b"))  # BUILD
            self._write_appends(obj.list_items, nxt)
            self._write_setitems(obj.dict_items, nxt)
        else:
            self._write_appends(obj.list_items, nxt)
            self._write_setitems(obj.dict_items, nxt)
            if obj.has_state:
                self._write(obj.state, nxt)
                self.buf.append(ord("b"))  # BUILD


def encode_pickle(root: Any) -> bytes:
    """Encode an IR tree into Python 2.7 compatible Pickle Protocol 2 bytes."""
    shared_ids = _find_shared_ids(root)
    return _Protocol2Encoder(shared_ids).encode(root)


def load_persistent_ir(path: str | Path) -> Any:
    """Read a zlib-compressed Ren'Py persistent file and decode to IR."""
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise InvalidPersistentError(f"Cannot read persistent file {path}: {exc}") from exc

    try:
        data = zlib.decompress(raw)
    except zlib.error as exc:
        raise InvalidPersistentError(
            f"Not a valid Ren'Py persistent file (zlib decompression failed): {exc}"
        ) from exc

    return decode_pickle(data)


def atomic_write_bytes(path: str | Path, payload: bytes) -> None:
    """Atomically write bytes to `path` via a same-directory temporary file + `os.replace`."""
    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(dst.parent),
            prefix=f".{dst.name}.",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_path = tf.name
            tf.write(payload)
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, str(dst))
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def save_persistent_ir(
    root: Any,
    path: str | Path,
    compress_level: int = 9,
    verify_roundtrip: bool = True,
) -> bytes:
    """Encode IR to Protocol 2, optionally verify readability, zlib-compress, and write atomically."""
    raw_pickle = encode_pickle(root)
    if verify_roundtrip:
        decode_pickle(raw_pickle)
    compressed = zlib.compress(raw_pickle, compress_level)
    atomic_write_bytes(path, compressed)
    return compressed
