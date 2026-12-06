"""B7：四种文档格式解析、表格语义和 PDF/TXT 边界回归。"""
import codecs
import io
import re
import unittest
import zipfile
from xml.sax.saxutils import escape

from documents import DocumentError, extract_chunks
from graph_extract import extract_graph
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def _p(text, style=None, list_level=None):
    props = []
    if style:
        props.append(f'<w:pStyle w:val="{style}"/>')
    if list_level is not None:
        props.append(f'<w:numPr><w:ilvl w:val="{list_level}"/></w:numPr>')
    ppr = f"<w:pPr>{''.join(props)}</w:pPr>" if props else ""
    return f"<w:p>{ppr}<w:r><w:t>{escape(text)}</w:t></w:r></w:p>"


def _cell(text, span=1, vmerge=None):
    props = []
    if span > 1:
        props.append(f'<w:gridSpan w:val="{span}"/>')
    if vmerge is not None:
        props.append(f'<w:vMerge w:val="{vmerge}"/>')
    tcpr = f"<w:tcPr>{''.join(props)}</w:tcPr>" if props else ""
    return f"<w:tc>{tcpr}<w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:tc>"


def _table(rows):
    out = ["<w:tbl><w:tblPr/><w:tblGrid>"]
    columns = max((len(row) for row in rows), default=1)
    out.extend('<w:gridCol w:w="2400"/>' for _ in range(columns))
    out.append("</w:tblGrid>")
    for row in rows:
        out.append("<w:tr>")
        out.extend(row)  # rows contain prebuilt tc XML
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def _docx(body):
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml.encode("utf-8"))
    return buffer.getvalue()


def _pdf(pages):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=200)
        if text:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
            })
            stream = DecodedStreamObject()
            stream.set_data(("BT /F1 12 Tf 20 150 Td (" + text + ") Tj ET").encode("latin-1"))
            page[NameObject("/Contents")] = stream
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


def _facts(filename, content):
    chunks = extract_chunks(filename, content)
    document = {"id": "b7-doc", "version": 1, "file_name": filename,
                "library": "personal", "role_code": "", "owner": "alice"}
    facts = []
    for location, text in chunks:
        graph = extract_graph(document, [{"location": location, "content": text}])
        facts.extend(graph["facts"])
    return facts, chunks


def _vertical_rows():
    return [
        ["项目", "记录"],
        ["批次", "B20260706009"],
        ["物料", "防水接头（WATER-JOINT）"],
        ["库位", "A-02-08"],
        ["在手数量", "99"],
        ["可用数量", "97"],
        ["冻结数量", "2"],
        ["冻结原因", "质检不合格"],
        ["冻结记录编号", "FZ20260712203958828502"],
        ["业务单据", "INBOUND_ORDER"],
        ["来源单据编号", "8"],
    ]


class DocxB7Test(unittest.TestCase):
    def test_horizontal_table_core_fields_and_facts(self):
        body = _table([
            [_cell("批次"), _cell("物料"), _cell("库位"), _cell("在手"), _cell("可用"),
             _cell("冻结"), _cell("冻结原因")],
            [_cell("B20260706009"), _cell("WATER-JOINT"), _cell("A-02-08"),
             _cell("99"), _cell("97"), _cell("2"), _cell("质检不合格")],
        ])
        chunks = extract_chunks("horizontal.docx", _docx(body))
        text = "\n".join(body for _, body in chunks)
        for expected in ("在手数量=99", "可用数量=97", "冻结数量=2",
                         "冻结原因=质检不合格"):
            self.assertIn(expected, text)
        facts, _ = _facts("horizontal.docx", _docx(body))
        predicates = {fact["predicate"] for fact in facts}
        self.assertTrue({"属于物料", "存放于", "在手数量", "可用数量",
                         "冻结数量", "冻结原因"} <= predicates, predicates)

    def test_vertical_project_record_table_is_structured(self):
        rows = [[_cell(cell) for cell in row] for row in _vertical_rows()]
        chunks = extract_chunks("vertical.docx", _docx(_table(rows)))
        text = "\n".join(body for _, body in chunks)
        for expected in ("批次=B20260706009", "物料=防水接头",
                         "库位=A-02-08", "在手数量=99", "可用数量=97",
                         "冻结数量=2", "冻结原因=质检不合格",
                         "冻结记录=FZ20260712203958828502",
                         "业务单据=INBOUND_ORDER", "来源编号=8"):
            self.assertIn(expected, text)
        facts, chunks = _facts("vertical.docx", _docx(_table(rows)))
        predicates = {fact["predicate"] for fact in facts}
        self.assertTrue({"属于物料", "存放于", "在手数量", "可用数量",
                         "冻结数量", "冻结原因", "冻结记录",
                         "业务单据", "来源编号"} <= predicates, predicates)
        self.assertTrue(any("表格1" in location for location, _ in chunks))

    def test_heading_and_table_interleaving_keeps_order_and_context(self):
        body = (_p("业务记录", style="Heading1")
                + _p("这是说明段落。")
                + _table([[_cell("批次"), _cell("物料")],
                          [_cell("B20260706009"), _cell("WATER-JOINT")]])
                + _p("表格之后的段落。"))
        chunks = extract_chunks("heading.docx", _docx(body))
        texts = [text for _, text in chunks]
        locations = [location for location, _ in chunks]
        self.assertTrue(any(text.startswith("# 业务记录") for text in texts))
        self.assertTrue(any("说明段落" in text for text in texts))
        self.assertTrue(any("表格之后的段落" in text for text in texts))
        self.assertTrue(any("表格" in location for location in locations))
        self.assertTrue(any("业务记录" in location for location in locations))

    def test_list_level_is_retained(self):
        body = _p("一级条目", list_level=0) + _p("二级条目", list_level=1)
        chunks = extract_chunks("list.docx", _docx(body))
        text = "\n".join(body for _, body in chunks)
        self.assertIn("- 一级条目", text)
        self.assertIn("  - 二级条目", text)

    def test_merged_header_falls_back_to_raw_and_does_not_invent_fields(self):
        body = _table([
            [_cell("批次", span=2), _cell("物料")],
            [_cell("B20260706009"), _cell(""), _cell("WATER-JOINT")],
        ])
        chunks = extract_chunks("merged-header.docx", _docx(body))
        text = "\n".join(body for _, body in chunks)
        self.assertIn("B20260706009", text)
        self.assertIn("WATER-JOINT", text)
        self.assertNotIn("批次=B20260706009", text)

    def test_vertical_merge_does_not_duplicate_wrong_field(self):
        body = _table([
            [_cell("批次"), _cell("物料")],
            [_cell("B20260706009"), _cell("WATER-JOINT")],
            [_cell("", vmerge="continue"), _cell("A-02-08")],
        ])
        chunks = extract_chunks("vmerge.docx", _docx(body))
        text = "\n".join(body for _, body in chunks)
        self.assertIn("批次=B20260706009", text)
        self.assertNotIn("物料=B20260706009", text)

    def test_vertical_table_multiple_records_are_not_cross_associated(self):
        rows = [
            ["项目", "记录"],
            ["批次", "B20260706009"], ["物料", "WATER-JOINT"],
            ["批次", "B20260717006"], ["物料", "M-LOG-FLANGE"],
        ]
        chunks = extract_chunks(
            "multi.docx", _docx(_table([[_cell(cell) for cell in row] for row in rows])))
        self.assertEqual(len(chunks), 2)
        for _, body in chunks:
            self.assertEqual(body.count("批次="), 1)
            self.assertEqual(body.count("物料="), 1)
        self.assertIn("B20260706009", chunks[0][1])
        self.assertIn("B20260717006", chunks[1][1])
        self.assertNotIn("B20260717006", chunks[0][1])
        self.assertNotIn("B20260706009", chunks[1][1])


class PdfB7Test(unittest.TestCase):
    def test_two_text_pages_keep_page_locations(self):
        chunks = extract_chunks("two-pages.pdf", _pdf(["Page one QS-42", "Page two QS-43"]))
        self.assertEqual([location for location, _ in chunks], ["第 1 页", "第 2 页"])
        self.assertIn("QS-42", chunks[0][1])
        self.assertIn("QS-43", chunks[1][1])

    def test_all_blank_pages_fail_with_ocr_hint(self):
        with self.assertRaises(DocumentError) as error:
            extract_chunks("blank.pdf", _pdf(["", ""]))
        self.assertIn("OCR", str(error.exception))

    def test_partial_blank_pages_are_not_silently_successful(self):
        with self.assertRaises(DocumentError) as error:
            extract_chunks("partial.pdf", _pdf(["Page one QS-42", ""]))
        self.assertIn("第 2 页", str(error.exception))
        self.assertIn("部分页面无文本层", str(error.exception))


class TxtB7Test(unittest.TestCase):
    def test_utf8_bom_crlf(self):
        content = codecs.BOM_UTF8 + "# 标题\r\n批次 B20260706009\r\n".encode("utf-8")
        chunks = extract_chunks("bom.txt", content)
        self.assertEqual(chunks[0][0], "第 1–2 行")
        self.assertIn("B20260706009", chunks[0][1])

    def test_gb18030(self):
        chunks = extract_chunks("gb.txt", "中文资料 QS-42".encode("gb18030"))
        self.assertIn("QS-42", chunks[0][1])

    def test_utf16_le_and_be_bom(self):
        text = "中文资料 QS-42"
        for encoding, bom in (("utf-16-le", codecs.BOM_UTF16_LE),
                              ("utf-16-be", codecs.BOM_UTF16_BE)):
            with self.subTest(encoding=encoding):
                chunks = extract_chunks("utf16.txt", bom + text.encode(encoding))
                self.assertIn("QS-42", chunks[0][1])

    def test_invalid_encoding_fails_explicitly(self):
        with self.assertRaises(DocumentError):
            extract_chunks("bad.txt", b"\x81\x00\xff")


class TextTableChunkB7Test(unittest.TestCase):
    def test_long_markdown_table_keeps_header_and_all_rows(self):
        rows = ["| 批次 | 物料 | 库位 |", "| --- | --- | --- |"]
        rows += [f"| B20260706{i:03d} | WATER-JOINT-{i} | A-02-{i:02d} |"
                 for i in range(40)]
        chunks = extract_chunks("long.md", "\n".join(rows).encode("utf-8"))
        self.assertGreater(len(chunks), 1)
        for _, body in chunks:
            lines = body.splitlines()
            self.assertTrue(lines[0].startswith("| 批次"))
            self.assertTrue(any("---" in line for line in lines))
        data_rows = [line for _, body in chunks for line in body.splitlines()
                     if line.startswith("| B20260706")]
        self.assertEqual(len(data_rows), 40)
        self.assertTrue(all("第 1–42 行" in location for location, _ in chunks))

    def test_long_txt_table_keeps_all_rows(self):
        rows = ["| 批次 | 物料 |", "| --- | --- |"]
        rows += [f"| B20260707{i:03d} | MATERIAL-{i} |" for i in range(35)]
        chunks = extract_chunks("long.txt", "\n".join(rows).encode("utf-8"))
        data_rows = [line for _, body in chunks for line in body.splitlines()
                     if line.startswith("| B20260707")]
        self.assertEqual(len(data_rows), 35)
        self.assertTrue(all("| 批次 |" in body for _, body in chunks))

    def test_normal_paragraph_and_heading_are_not_forced_into_table_mode(self):
        text = "# 标题\n普通段落\n\n| 项目 | 记录 |\n| --- | --- |\n| 批次 | B20260706009 |\n"
        chunks = extract_chunks("mixed.md", text.encode("utf-8"))
        self.assertTrue(any("普通段落" in body for _, body in chunks))
        self.assertTrue(any("B20260706009" in body for _, body in chunks))
        self.assertTrue(any("标题" in location for location, _ in chunks))


class GraphParityB7Test(unittest.TestCase):
    CORE = {"属于物料", "存放于", "在手数量", "可用数量", "冻结数量",
            "冻结原因", "冻结记录", "业务单据", "来源编号"}

    def test_markdown_and_vertical_docx_core_facts_match(self):
        md_rows = ["| 项目 | 记录 |", "| --- | --- |"]
        md_rows += [f"| {key} | {value} |" for key, value in _vertical_rows()[1:]]
        md_facts, _ = _facts("same.md", "\n".join(md_rows).encode("utf-8"))
        docx_rows = [[_cell(cell) for cell in row] for row in _vertical_rows()]
        docx_facts, _ = _facts("same.docx", _docx(_table(docx_rows)))
        md_predicates = {fact["predicate"] for fact in md_facts}
        docx_predicates = {fact["predicate"] for fact in docx_facts}
        self.assertTrue(self.CORE <= md_predicates, md_predicates)
        self.assertTrue(self.CORE <= docx_predicates, docx_predicates)
        self.assertEqual(self.CORE & md_predicates, self.CORE & docx_predicates)


if __name__ == "__main__":
    unittest.main()
