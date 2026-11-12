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
    for index, page in enumerate(reader.pages, 1):
        yield f"第 {index} 页", page.extract_text() or ""


def read_docx(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > 1024 or sum(member.file_size for member in members) > MAX_DOCX_UNCOMPRESSED:
            raise DocumentError("DOCX 解压大小超出限制。")
        xml = archive.read("word/document.xml")
    if b"<!DOCTYPE" in xml.upper():
        raise DocumentError("DOCX 的文档结构不受支持。")
    document = ElementTree.fromstring(xml)
    paragraphs = [
        "".join(text.text or "" for text in node.iter(DOCX_NAMESPACE + "t"))
        for node in document.iter(DOCX_NAMESPACE + "p")
    ]
    for start in range(0, len(paragraphs), 6):
        end = min(start + 6, len(paragraphs))
        yield f"第 {start + 1}–{end} 段", "\n".join(paragraphs[start:end])


def read_text(content, markdown):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("gb18030")
        except UnicodeDecodeError as error:
            raise DocumentError("文本编码无法读取，请另存为 UTF-8。") from error
    if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
        raise DocumentError("检测到非文本内容，请上传有效的文本文件。")
    heading = ""
    first_line = 1
    lines = []
    for index, line in enumerate(text.splitlines(), 1):
        if markdown and re.match(r"^#{1,6} ", line):
            if lines:
                yield text_location(heading, first_line, index - 1), "\n".join(lines)
            heading = line.split(" ", 1)[1].strip()[:100]
            first_line = index
            lines = []
        if len(lines) >= 30:
            yield text_location(heading, first_line, index - 1), "\n".join(lines)
            first_line = index
            lines = []
        lines.append(line)
    if lines:
        yield text_location(heading, first_line, first_line + len(lines) - 1), "\n".join(lines)


def text_location(heading, start, end):
    location = f"第 {start}–{end} 行" if start != end else f"第 {start} 行"
    return f"{heading} · {location}" if heading else location


def split_blocks(blocks):
    chunks = []
    for location, text in blocks:
        cleaned = "\n".join(line.strip() for line in text.replace("\x00", "").splitlines()).strip()
        start = 0
        while start < len(cleaned):
            end = min(start + CHUNK_SIZE, len(cleaned))
            if end < len(cleaned):
                stop = max(cleaned.rfind(mark, start + CHUNK_SIZE // 2, end) for mark in "。！？\n")
                if stop >= 0:
                    end = stop + 1
            content = cleaned[start:end].strip()
            if content:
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
