import codecs
import io
import re
import unicodedata
import zipfile
from pathlib import PurePath
from xml.etree import ElementTree

from pypdf import PdfReader

from storage import KnowledgeError


FILE_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}
DOCX_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CHUNK_SIZE = 850
CHUNK_OVERLAP = 100
MAX_CHUNKS = 500
MAX_PAGES = 250
MAX_DOCX_UNCOMPRESSED = 48 * 1024 * 1024


class DocumentError(ValueError):
    pass


def validate_file(filename, content):
    name = unicodedata.normalize("NFC", filename or "").strip()
    if not name or len(name) > 180 or re.search(r'[\x00-\x1f\x7f/\\:"<>|?*]', name):
        raise KnowledgeError(400, "文件名为空、过长或包含不支持的字符。")
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in name):
        raise KnowledgeError(400, "文件名包含不支持的字符。")
    suffix = PurePath(name).suffix.lower()
    if suffix not in FILE_TYPES:
        raise KnowledgeError(415, "请选择 PDF、DOCX、TXT 或 Markdown 文件。")
    if not content:
        raise KnowledgeError(400, "文件内容为空。")
    if suffix == ".pdf" and not content.startswith(b"%PDF-"):
        raise KnowledgeError(415, "文件内容与 PDF 格式不符。")
    if suffix == ".docx" and not content.startswith(b"PK\x03\x04"):
        raise KnowledgeError(415, "文件内容与 DOCX 格式不符。")
    return name, FILE_TYPES[suffix]


def read_pdf(content):
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        raise DocumentError("请先解除 PDF 加密后重新上传。")
    if len(reader.pages) > MAX_PAGES:
        raise DocumentError("PDF 超过 250 页，请拆分后上传。")
    pages, empty_pages = [], []
    for index, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append((f"第 {index} 页", text))
        else:
            empty_pages.append(index)
    if not pages:
        raise DocumentError("PDF 全部页面无文本层，扫描件需要 OCR 或转为可搜索 PDF。")
    if empty_pages:
        locations = "、".join(f"第 {index} 页" for index in empty_pages)
        raise DocumentError(
            f"PDF 部分页面无文本层（{locations}），这些页面无法索引；"
            "请转为可搜索 PDF 或补充 OCR 后重新上传。")
    for location, text in pages:
        yield location, text


def _extract_cell_text(cell_node):
    """递归提取单元格内所有 w:t 节点的文本，单元格内多个段落用换行符连接。"""
    paragraph_texts = []
    for p in cell_node.iter(DOCX_NAMESPACE + "p"):
        texts = [t.text or "" for t in p.iter(DOCX_NAMESPACE + "t")]
        if texts:
            paragraph_texts.append("\n".join(texts))
    return "\n".join(paragraph_texts) if paragraph_texts else ""


# 受控的表头别名映射：仅用于明确识别的简单表头
TABLE_HEADER_ALIASES = {
    # 批次字段
    "批次": "批次", "批次编号": "批次", "批号": "批次", "批次号": "批次",
    # 物料字段
    "物料": "物料", "物料名称": "物料", "物料编码": "物料", "物料编号": "物料",
    # 库位字段
    "库位": "库位", "储存位置": "库位", "存放位置": "库位", "货位": "库位",
    # 单据字段
    "单据": "单据", "单据编号": "单据", "调整单号": "单据", "来源单据": "单据",
    # 状态字段
    "状态": "状态", "批次状态": "状态", "库存状态": "状态",
    # 库存明细/流水字段（保留原始表头语义，避免退化成“列N”）
    "库存记录编号": "库存记录编号", "库存记录号": "库存记录编号",
    "在手": "在手数量", "在手数量": "在手数量",
    "可用": "可用数量", "可用数量": "可用数量",
    "冻结": "冻结数量", "冻结数量": "冻结数量",
    "库存数量": "库存数量", "库存总量": "库存数量", "总库存": "库存数量",
    "冻结原因": "冻结原因", "冻结记录": "冻结记录", "冻结记录编号": "冻结记录",
    "业务单据": "业务单据", "来源单据编号": "来源编号",
    "来源编号": "来源编号", "来源单号": "来源编号",
    "流水编号": "流水编号", "流水类型": "流水类型",
    "变更前": "变更前", "变化": "变化", "变化量": "变化", "变更后": "变更后",
}


def _detect_table_headers(cells_texts):
    """检测表头行：如果第一行的单元格文本与受控别名匹配，则返回字段映射。

    返回值:
      - mapping: {列索引: 字段名} 或 None（如果无法识别表头）
      - 是否为明确表头
    """
    mapping = {}
    # 长别名优先，避免「冻结」抢先匹配「冻结原因」、「状态」抢先匹配「库存状态」。
    aliases_by_length = sorted(TABLE_HEADER_ALIASES.items(),
                               key=lambda item: len(item[0]), reverse=True)
    for idx, text in enumerate(cells_texts):
        normalized = None
        stripped = text.strip()
        for alias, field in aliases_by_length:
            if stripped == alias or stripped == alias.replace(" ", ""):
                normalized = field
                break
        if normalized is None:
            for alias, field in aliases_by_length:
                if alias in stripped:
                    normalized = field
                    break
        if normalized:
            mapping[idx] = normalized
    if not mapping:
        return None, False
    # 只有当检测到至少2列有明确映射时才视为有效表头
    return mapping, len(mapping) >= 2


_DOCX_HEADING_STYLE = re.compile(r"(?i)^(?:heading|标题)\s*([1-6])$")
_VERTICAL_KEY_HEADERS = {"项目", "字段", "条目", "属性", "字段名"}
_VERTICAL_VALUE_HEADERS = {"记录", "内容", "值", "说明", "结果", "信息"}
_LIST_INDENT = "  "


def _paragraph_text(node):
    """提取段落文字，并保留可识别的列表层级。"""
    text = "".join(t.text or "" for t in node.iter(DOCX_NAMESPACE + "t"))
    ppr = node.find(DOCX_NAMESPACE + "pPr")
    numpr = ppr.find(DOCX_NAMESPACE + "numPr") if ppr is not None else None
    if numpr is not None and text.strip():
        level_node = numpr.find(DOCX_NAMESPACE + "ilvl")
        try:
            level = int(level_node.get(DOCX_NAMESPACE + "val") or "0") if level_node is not None else 0
        except (TypeError, ValueError):
            level = 0
        text = _LIST_INDENT * max(0, min(level, 6)) + "- " + text
    return text


def _paragraph_heading(node):
    ppr = node.find(DOCX_NAMESPACE + "pPr")
    style = ppr.find(DOCX_NAMESPACE + "pStyle") if ppr is not None else None
    if style is None:
        return 0
    value = (style.get(DOCX_NAMESPACE + "val") or style.get("val") or "").strip()
    match = _DOCX_HEADING_STYLE.fullmatch(value)
    if match:
        return int(match.group(1))
    if value.lower() in {"title", "标题"}:
        return 1
    if value.isdigit() and 1 <= int(value) <= 6:
        return int(value)
    return 0


def _canonical_table_field(text):
    mapping, _clear = _detect_table_headers([text])
    return mapping.get(0) if mapping else None


# 纵向表需要区分“物料名称”和“物料编码”，否则同名列会被误判为重复主键而拆行。
# 该映射只用于纵向键值表，不改变横向表格既有的表头识别与测试语义。
_VERTICAL_FIELD_ALIASES = dict(TABLE_HEADER_ALIASES)
_VERTICAL_FIELD_ALIASES.update({"物料编码": "物料编码", "物料编号": "物料编码"})


def _vertical_canonical_field(text):
    stripped = text.strip()
    if stripped in _VERTICAL_FIELD_ALIASES:
        return _VERTICAL_FIELD_ALIASES[stripped]
    return _canonical_table_field(stripped)


def _is_vertical_table(first_row):
    return (len(first_row) == 2
            and first_row[0].strip() in _VERTICAL_KEY_HEADERS
            and first_row[1].strip() in _VERTICAL_VALUE_HEADERS)


def _vertical_table_fields(rows):
    """把“项目/记录”纵向表转换为规范键值；未知键保留原文但不生成事实。"""
    fields = []
    for row in rows[1:]:
        if len(row) < 2:
            continue
        key, value = row[0].strip(), row[1].strip()
        if not key or not value:
            continue
        if "物料" in key and "批次" in key:
            batch = re.search(r"(?<![A-Z0-9])B\d{11,16}(?![A-Z0-9])", value)
            if batch:
                fields.append(("批次", batch.group(0)))
            material = re.search(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}", value)
            if material and not re.fullmatch(r"[A-Z]{1,6}-\d{2}-\d{2}", material.group(0)):
                fields.append(("物料", material.group(0)))
            continue
        fields.append((_vertical_canonical_field(key) or key, value))
    return fields


def _vertical_table_records(rows):
    """按重复的业务主键拆分纵向表，避免多个批次字段串到同一记录。"""
    records, current, seen = [], [], set()
    for key, value in _vertical_table_fields(rows):
        canonical = _vertical_canonical_field(key) or key
        if current and canonical in seen and canonical in {"批次", "物料", "库位", "单据"}:
            records.append(current)
            current, seen = [], set()
        current.append((key, value))
        seen.add(canonical)
    if current:
        records.append(current)
    return records


def _int_val(element, name, default=1):
    if element is None:
        return default
    value = element.get(DOCX_NAMESPACE + name) or element.get(name)
    try:
        return max(1, int(value)) if value is not None else default
    except (TypeError, ValueError):
        return default


def _docx_table_rows(table):
    """展开常见 gridSpan/vMerge，返回按网格列对齐的行和表头合并标记。"""
    rows, previous = [], []
    header_has_merge = False
    for row_index, tr in enumerate(table.findall(DOCX_NAMESPACE + "tr")):
        cells, grid = [], 0
        for tc in tr.findall(DOCX_NAMESPACE + "tc"):
            text = _extract_cell_text(tc)
            props = tc.find(DOCX_NAMESPACE + "tcPr")
            span_node = props.find(DOCX_NAMESPACE + "gridSpan") if props is not None else None
            span = _int_val(span_node, "val", 1)
            merge_node = props.find(DOCX_NAMESPACE + "vMerge") if props is not None else None
            merge = (merge_node.get(DOCX_NAMESPACE + "val") or merge_node.get("val") or "continue") \
                if merge_node is not None else None
            if row_index == 0 and (span > 1 or merge_node is not None):
                header_has_merge = True
            if merge == "continue" and grid < len(previous):
                text = previous[grid]
            for offset in range(span):
                cells.append(text if offset == 0 else "")
                grid += 1
        rows.append(cells)
        previous = cells
    return rows, header_has_merge


def _guess_bomless_utf16(content):
    """BOM 在链路中缺失时按 NUL 字节分布判断 UTF-16 端序。

    仅在样本同时满足“数量足够”和“明显不对称”时判定，避免把 UTF-8 /
    GB18030 文本或二进制内容误判为 UTF-16。
    """
    sample = content[:4096]
    size = len(sample) - len(sample) % 2
    if size < 8:
        return None
    even_zeros = sample[0:size:2].count(0)
    odd_zeros = sample[1:size:2].count(0)
    # ASCII 字符在 UTF-16 中会产生一个 NUL：LE 落在奇数位，BE 落在偶数位。
    if odd_zeros >= 4 and odd_zeros >= even_zeros * 8 + 4:
        return "utf-16-le"
    if even_zeros >= 4 and even_zeros >= odd_zeros * 8 + 4:
        return "utf-16-be"
    return None


def _decode_text(content):
    """只使用项目既有编码范围，不引入大型编码识别依赖。

    先按 BOM 显式解码 UTF-16 LE / BE（不再依赖 "utf-16" 的自动嗅探），
    再对丢失 BOM 的 UTF-16 做保守识别，最后回退 UTF-8 / GB18030。
    这样上传链路即使未保留 BOM，也不会把 UTF-16 误判成 UTF-8 或 GB18030。
    """
    if content.startswith(codecs.BOM_UTF16_LE):
        try:
            return content[len(codecs.BOM_UTF16_LE):].decode("utf-16-le")
        except UnicodeDecodeError as error:
            raise DocumentError("文本编码无法读取，请另存为 UTF-8 或 GB18030。") from error
    if content.startswith(codecs.BOM_UTF16_BE):
        try:
            return content[len(codecs.BOM_UTF16_BE):].decode("utf-16-be")
        except UnicodeDecodeError as error:
            raise DocumentError("文本编码无法读取，请另存为 UTF-8 或 GB18030。") from error
    guessed = _guess_bomless_utf16(content)
    if guessed:
        try:
            return content.decode(guessed)
        except UnicodeDecodeError:
            pass
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return content.decode("gb18030").lstrip("\ufeff")
        except UnicodeDecodeError as error:
            raise DocumentError("文本编码无法读取，请另存为 UTF-8、GB18030 或带 BOM 的 UTF-16。") from error


def _is_table_line(line):
    stripped = line.strip()
    return stripped.startswith("|") and stripped.count("|") >= 2


def _is_table_separator(line):
    cells = [part.strip() for part in line.strip().strip("|").split("|")]
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def read_docx(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > 1024 or sum(member.file_size for member in members) > MAX_DOCX_UNCOMPRESSED:
            raise DocumentError("DOCX 解压大小超出限制。")
        xml = archive.read("word/document.xml")
    if b"<!DOCTYPE" in xml.upper():
        raise DocumentError("DOCX 的文档结构不受支持。")
    document = ElementTree.fromstring(xml)
    body = document.find(DOCX_NAMESPACE + "body")
    if body is None:
        raise DocumentError("DOCX 缺少正文结构。")

    # 按 w:body 直接子元素顺序遍历，保持正文段落与表格的原始先后顺序。
    blocks = []
    paragraph_buffer = []  # [(段号, 文本)]
    paragraph_number = 0
    heading_text = ""
    table_index = 0

    def with_heading(label):
        return f"{heading_text} · {label}" if heading_text else label

    def flush_paragraphs():
        """保持原有每 6 段分组，并在 location 中补充当前标题上下文。"""
        for start in range(0, len(paragraph_buffer), 6):
            group = paragraph_buffer[start:start + 6]
            first, last = group[0][0], group[-1][0]
            label = f"第 {first}–{last} 段"
            blocks.append((with_heading(label), "\n".join(text for _, text in group)))
        paragraph_buffer.clear()

    for child in body:
        if child.tag == DOCX_NAMESPACE + "p":
            paragraph_number += 1
            level = _paragraph_heading(child)
            text = _paragraph_text(child)
            if level:
                flush_paragraphs()
                heading_text = text.strip()[:100]
                if heading_text:
                    blocks.append((with_heading(f"标题{level} · 第 {paragraph_number} 段"),
                                   ("#" * level) + " " + heading_text))
                continue
            paragraph_buffer.append((paragraph_number, text))
            if len(paragraph_buffer) >= 6:
                flush_paragraphs()

        elif child.tag == DOCX_NAMESPACE + "tbl":
            flush_paragraphs()
            table_index += 1
            rows, header_has_merge = _docx_table_rows(child)
            if not rows:
                blocks.append((with_heading(f"表格{table_index}"), ""))
                continue

            row_texts = ["  │  ".join(row) for row in rows]
            first_row = rows[0]

            # 常见纵向“项目/记录”表：合并为同一业务记录，保留字段键值语义。
            if _is_vertical_table(first_row):
                records = _vertical_table_records(rows)
                if records and any(any(_canonical_table_field(key) for key, _ in record)
                                   for record in records):
                    for record in records:
                        row_text = "\n".join(f"{key}={value}" for key, value in record)
                        label = (f"表格{table_index} 第2–{len(rows)}行"
                                 if len(rows) > 1 else f"表格{table_index}")
                        blocks.append((with_heading(label), row_text))
                    continue

            header_mapping, has_clear_header = _detect_table_headers(first_row)
            # 表头本身发生合并时，列语义不可靠，退回原文，避免生成错误字段。
            if header_has_merge:
                has_clear_header = False

            if has_clear_header and header_mapping:
                for row_idx, cells in enumerate(rows[1:], 2):
                    field_values = {}
                    for col_idx, cell_text in enumerate(cells):
                        field_name = header_mapping.get(col_idx, f"列{col_idx + 1}")
                        if "=" in cell_text:
                            _, value = cell_text.split("=", 1)
                            field_values[field_name] = value.strip()
                        elif field_name in TABLE_HEADER_ALIASES.values() or field_name in (
                                "批次", "物料", "库位", "单据", "状态"):
                            field_values[field_name] = cell_text.strip()
                        else:
                            field_values[f"列{col_idx + 1}"] = cell_text.strip()
                    lines = [f"{key}={value}" for key, value in field_values.items() if value]
                    if lines:
                        blocks.append((with_heading(f"表格{table_index} 第{row_idx}行"),
                                       "\n".join(lines)))
            else:
                # 无明确表头或复杂表头：保留原文，不生成结构化关系。
                blocks.append((with_heading(f"表格{table_index}"), "\n".join(row_texts)))

    flush_paragraphs()
    for location, text in blocks:
        yield location, text


def read_text(content, markdown):
    text = _decode_text(content)
    if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
        raise DocumentError("检测到非文本内容，请上传有效的文本文件。")
    heading = ""
    buffer = []
    buffer_start = 1
    lines = text.splitlines()

    def flush_buffer(end):
        nonlocal buffer
        if buffer:
            yield text_location(heading, buffer_start, end), "\n".join(buffer)
            buffer = []

    index = 0
    while index < len(lines):
        line = lines[index]
        line_number = index + 1
        if markdown and re.match(r"^#{1,6} ", line):
            yield from flush_buffer(line_number - 1)
            heading = line.split(" ", 1)[1].strip()[:100]
            buffer = [line]
            buffer_start = line_number
            index += 1
            continue

        if _is_table_line(line):
            yield from flush_buffer(line_number - 1)
            table_start = line_number
            table_lines = [line]
            index += 1
            while index < len(lines) and _is_table_line(lines[index]):
                table_lines.append(lines[index])
                index += 1
            yield (text_location(heading, table_start, table_start + len(table_lines) - 1),
                   "\n".join(table_lines))
            continue

        if not buffer:
            buffer_start = line_number
        buffer.append(line)
        if len(buffer) >= 30:
            yield text_location(heading, buffer_start, line_number), "\n".join(buffer)
            buffer = []
        index += 1

    if buffer:
        yield text_location(heading, buffer_start, buffer_start + len(buffer) - 1), "\n".join(buffer)


def text_location(heading, start, end):
    location = f"第 {start}–{end} 行" if start != end else f"第 {start} 行"
    return f"{heading} · {location}" if heading else location


def _split_table_block(location, lines):
    """按完整数据行切分管道表格，并在后续块重复表头。"""
    header_count = 1
    if len(lines) >= 2 and _is_table_separator(lines[1]):
        header_count = 2
    header = lines[:header_count]
    chunks = []
    current = list(header)
    for row in lines[header_count:]:
        candidate = current + [row]
        if len("\n".join(candidate)) > CHUNK_SIZE and len(current) > header_count:
            chunks.append((location, "\n".join(current).strip()))
            current = list(header)
        current.append(row)
    chunks.append((location, "\n".join(current).strip()))
    return chunks


def split_blocks(blocks):
    chunks = []
    for location, text in blocks:
        cleaned = "\n".join(line.rstrip() for line in text.replace("\x00", "").splitlines()).strip()
        table_lines = [line for line in cleaned.splitlines() if line.strip()]
        if table_lines and all(_is_table_line(line) for line in table_lines):
            for location, table_chunk in _split_table_block(location, table_lines):
                if table_chunk:
                    chunks.append((location, table_chunk))
                if len(chunks) > MAX_CHUNKS:
                    raise DocumentError("资料正文过长，请拆分后上传。")
            continue
        start = 0
        while start < len(cleaned):
            end = min(start + CHUNK_SIZE, len(cleaned))
            if end < len(cleaned):
                stop = max(cleaned.rfind(mark, start + CHUNK_SIZE // 2, end) for mark in "。！？\n")
                if stop >= 0:
                    end = stop + 1
            content = cleaned[start:end].rstrip()
            if content.strip():
                chunks.append((location, content))
            if len(chunks) > MAX_CHUNKS:
                raise DocumentError("资料正文过长，请拆分后上传。")
            if end == len(cleaned):
                break
            start = end - CHUNK_OVERLAP
    if not chunks:
        raise DocumentError("未找到可索引的正文。扫描 PDF 请先转为可搜索 PDF。")
    return chunks


def extract_chunks(filename, content):
    suffix = PurePath(filename).suffix.lower()
    try:
        if suffix == ".pdf":
            return split_blocks(read_pdf(content))
        if suffix == ".docx":
            return split_blocks(read_docx(content))
        return split_blocks(read_text(content, markdown=suffix == ".md"))
    except DocumentError:
        raise
    except Exception as error:
        raise DocumentError("文件损坏或正文无法读取，请确认文件格式后重新上传。") from error
