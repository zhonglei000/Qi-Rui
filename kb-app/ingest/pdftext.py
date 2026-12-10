"""纯 stdlib PDF 文本抽取兜底（pdftotext 不可用时使用）。

覆盖「有文字层」的常见 PDF：FlateDecode 解压、内容流里的 Tj/TJ/'/" 文本算子、
ToUnicode CMap。解不出来就返回空串，由上层按「扫描版」处理。
"""

import re
import zlib

OBJ_RE = re.compile(rb"(?<![0-9])(\d+)\s+\d+\s+obj\b")
STREAM_RE = re.compile(rb"stream\r?\n")
NUMBER_RE = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")
TEXT_OPS = (b"Tj", b"TJ", b"'", b'"')
MAP_TABLE = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b",
             b"f": b"\f", b"(": b"(", b")": b")", b"\\": b"\\"}


def extract(data):
    """从 PDF 原始字节里尽量抽出文本；抽不到返回空串。"""
    if not data:
        return ""
    objects = _objects(data)
    cmap = _cmap_of(objects)
    chunks = []
    for header, stream in objects.values():
        body = _decode_stream(header, stream)
        if not body or b"BT" not in body:
            continue
        if b"beginbfchar" in body or b"beginbfrange" in body:
            continue
        if not any(op in body for op in TEXT_OPS):
            continue
        text = _extract_text(body, cmap).strip()
        if text:
            chunks.append(text)
    return "\n\n".join(chunks)


def _objects(data):
    """返回 {objnum: (dict_header, stream_or_None)}，按文件出现顺序。"""
    found = {}
    for match in OBJ_RE.finditer(data):
        start = match.end()
        end = data.find(b"endobj", start)
        if end < 0:
            end = len(data)
        body = data[start:end]
        header, stream = body, None
        stream_match = STREAM_RE.search(body)
        if stream_match:
            header = body[:stream_match.start()]
            raw = body[stream_match.end():]
            tail = raw.rfind(b"endstream")
            if tail >= 0:
                raw = raw[:tail]
            stream = raw[:-2] if raw.endswith(b"\r\n") else raw.rstrip(b"\r\n")
        found[int(match.group(1))] = (header, stream)
    return found


def _decode_stream(header, stream):
    if stream is None:
        return None
    if b"FlateDecode" not in header:
        return stream
    for candidate in (stream, stream.strip()):
        try:
            return zlib.decompress(candidate)
        except zlib.error:
            continue
    try:
        return zlib.decompressobj().decompress(stream)
    except zlib.error:
        return None


def _cmap_of(objects):
    mapping = {}
    for header, stream in objects.values():
        body = _decode_stream(header, stream)
        if not body or (b"beginbfchar" not in body and b"beginbfrange" not in body):
            continue
        mapping.update(_parse_cmap(body))
    return mapping


def _parse_cmap(text):
    mapping = {}
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            mapping[int(src, 16)] = _hex_text(dst)
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", text, re.S):
        for match in re.finditer(
                rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[(.*?)\])",
                block, re.S):
            low, high = int(match.group(1), 16), int(match.group(2), 16)
            single = match.group(3)
            if single:
                base = int(single, 16)
                width = len(single)
                for code in range(low, min(high, low + 65535) + 1):
                    mapping[code] = _hex_text(("%0*X" % (width, base + code - low)).encode())
            else:
                for index, item in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", match.group(4) or b"")):
                    if low + index > high:
                        break
                    mapping[low + index] = _hex_text(item)
    return mapping


def _hex_text(value):
    try:
        raw = bytes.fromhex(value.decode("ascii"))
    except (ValueError, AttributeError):
        return ""
    if len(raw) % 2:
        raw += b"\x00"
    return raw.decode("utf-16-be", "replace")


def _extract_text(content, cmap):
    out, operands, array = [], [], None
    for kind, value in _tokenize(content):
        if kind == "open":
            array = []
        elif kind == "close":
            operands.append(("array", array or []))
            array = None
        elif array is not None:
            array.append((kind, value))
        elif kind == "op":
            out.append(_apply(value, operands, cmap))
            operands = []
        else:
            operands.append((kind, value))
    return "".join(out)


def _apply(op, operands, cmap):
    if op == b"Tj":
        return _decode(operands[-1], cmap) if operands else ""
    if op == b"TJ":
        if not operands or operands[-1][0] != "array":
            return ""
        return "".join(_decode(item, cmap) if item[0] in ("str", "hex")
                       else " " for item in operands[-1][1])
    if op in (b"'", b'"'):
        return "\n" + (_decode(operands[-1], cmap) if operands else "")
    if op in (b"Td", b"TD", b"T*"):
        return "\n"
    return ""


def _decode(item, cmap):
    kind, value = item
    if kind == "str":
        raw = value
    elif kind == "hex":
        raw = _hex_bytes(value)
    else:
        return ""
    if cmap:
        return _cmap_decode(raw, cmap)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _hex_bytes(value):
    cleaned = re.sub(rb"[^0-9A-Fa-f]", b"", value or b"")
    if len(cleaned) % 2:
        cleaned += b"0"
    try:
        return bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return b""


def _cmap_decode(raw, cmap):
    wide = max(cmap) > 255 or (len(raw) % 2 == 0 and min(cmap) > 255)
    if wide and len(raw) % 2 == 0:
        out = []
        for index in range(0, len(raw), 2):
            code = raw[index] << 8 | raw[index + 1]
            out.append(cmap.get(code) or chr(code))
        return "".join(out)
    out = []
    for code in raw:
        out.append(cmap.get(code) or chr(code))
    return "".join(out)


def _tokenize(content):
    index, size = 0, len(content)
    while index < size:
        char = content[index:index + 1]
        if char in b" \t\r\n\f\x00":
            index += 1
        elif char == b"%":
            stop = content.find(b"\n", index)
            index = size if stop < 0 else stop + 1
        elif char == b"(":
            literal, index = _literal(content, index)
            yield ("str", literal)
        elif char == b"<":
            if content[index + 1:index + 2] == b"<":
                index += 2
                yield ("op", b"<<")
                continue
            stop = content.find(b">", index)
            if stop < 0:
                return
            yield ("hex", content[index + 1:stop])
            index = stop + 1
        elif char == b">":
            index += 2 if content[index + 1:index + 2] == b">" else 1
        elif char == b"[":
            yield ("open", b"[")
            index += 1
        elif char == b"]":
            yield ("close", b"]")
            index += 1
        elif char in b"{}":
            index += 1
        elif char == b"/":
            stop = index + 1
            while stop < size and content[stop:stop + 1] not in b" \t\r\n\f()<>[]{}/%":
                stop += 1
            yield ("name", content[index:stop])
            index = stop
        else:
            stop = index
            while stop < size and content[stop:stop + 1] not in b" \t\r\n\f()<>[]{}/%":
                stop += 1
            token = content[index:stop]
            index = stop
            if NUMBER_RE.match(token):
                yield ("num", token)
            else:
                yield ("op", token)


def _literal(content, index):
    """解析 (...) 字面串，处理转义与成对括号。"""
    buffer = bytearray()
    depth = 1
    index += 1
    while index < len(content) and depth:
        char = content[index:index + 1]
        if char == b"\\":
            index += 1
            escaped = content[index:index + 1]
            if escaped in MAP_TABLE:
                buffer += MAP_TABLE[escaped]
            elif escaped and escaped.isdigit():
                digits = re.match(rb"[0-7]{1,3}", content[index:index + 3])
                if digits:
                    buffer.append(int(digits.group(0), 8) & 0xFF)
                    index += len(digits.group(0)) - 1
            elif escaped:
                buffer += escaped
            index += 1
        elif char == b"(":
            depth += 1
            buffer += char
            index += 1
        elif char == b")":
            depth -= 1
            if depth:
                buffer += char
            index += 1
        else:
            buffer += char
            index += 1
    return bytes(buffer), index
