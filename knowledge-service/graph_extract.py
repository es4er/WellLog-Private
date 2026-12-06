"""Extract only source-backed mentions and explicit record fields, without LLM guesses."""
import hashlib
import re


EXTRACTOR_VERSION = "records-v5"

# 正则使用前后断言而非 \b：中文属于 \w，紧贴中文的编号在 \b 下无法命中。
BATCH = re.compile(r"(?<![A-Z0-9])B\d{11,16}(?![A-Z0-9])")
LOCATION = re.compile(r"(?<![A-Z0-9-])[A-Z]{1,6}-\d{2}-\d{2}(?![A-Z0-9-])")
# 真实资料中出现的单据/记录编号类型：
#   TXN/ST/ADJ/FZ/IN/OUT + 纯数字
#   INBOUND/QC/PICK/WO/ISSUE/MT + 纯数字
#   PDF-IN/DOCX-INV/MD-MAINT + 年-序号
ORDER = re.compile(
    r"(?<![A-Z0-9])(?:TXN|ST|ADJ|FZ|IN|OUT)\d{12,24}(?![A-Z0-9])"
    r"|(?<![A-Z0-9])(?:INBOUND|QC|PICK|WO|ISSUE|MT)\d{6,24}(?![A-Z0-9])"
    r"|(?<![A-Z0-9])(?:PDF-IN|DOCX-INV|MD-MAINT)-\d{4}-\d{3}(?![A-Z0-9])"
)
CODE = re.compile(r"(?<![A-Z0-9-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}(?![A-Z0-9-])")
ALIAS = re.compile(r"([\u3400-\u9fffA-Za-z0-9]{2,24})[（(]([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)[）)]")
NUMBER = re.compile(r"(在手|可用|预留|冻结|账面|实盘|差异)(?:数量)?\s*[:：]?\s*(-?\d+(?:\.\d+)?)")
TERMS = {
    "岗位": ("系统管理员", "库存管理员", "仓管员", "质检员", "PMC计划员", "生产工人"),
    "业务概念": ("库位占用率", "安全库存", "可用库存", "冻结库存", "预留库存", "盘点差异", "库存调整", "库存盘点", "批次追溯", "出库复核", "收货", "质检", "入库", "出库", "移库", "冻结", "解冻", "补货"),
    "资料分类": ("公共资料", "岗位资料", "个人资料"),
    "仓库": ("主仓库",),
    "库区": ("备料区", "待检区", "隔离区", "合格品区"),
}

# DOCX 表格结构化文本的列分隔符（视觉标记，不推断列结构）
DOCX_TABLE_COL_SEP = "  │  "

# 受控字段别名 → 规范字段名。
# 只接受明确的业务字段，避免把普通句子误当成键值关系。
FIELD_ALIASES = {
    # 批次
    "批次": "批次", "批次编号": "批次", "批号": "批次", "批次号": "批次",
    # 物料：名称与编码分开保存，避免同名列误拆记录
    "物料": "物料", "物料名称": "物料", "物料编码": "物料编码", "物料编号": "物料编码",
    # 库位
    "库位": "库位", "储存位置": "库位", "存放位置": "库位", "货位": "库位",
    "发料库位": "发料库位",
    # 单据/记录
    "单据": "业务单据", "单据编号": "业务单据", "调整单号": "业务单据",
    "业务单据": "业务单据", "来源单据": "业务单据", "关联入库单": "业务单据",
    "入库单": "业务单据", "入库单编号": "业务单据",
    "来源编号": "来源编号", "来源单据编号": "来源编号", "来源单号": "来源编号",
    "记录编号": "记录编号", "维护记录编号": "记录编号",
    "生产工单": "生产工单", "生产工单编号": "生产工单", "工单编号": "生产工单",
    "领料单": "领料单", "领料单编号": "领料单",
    "质检单": "质检单", "质检单编号": "质检单",
    "冻结记录": "冻结记录", "冻结记录编号": "冻结记录",
    # 状态/结果
    "状态": "状态", "批次状态": "状态", "库存状态": "状态", "单据状态": "状态",
    "记录状态": "状态",
    "质检结果": "质检结果",
    "冻结原因": "冻结原因",
    # 库存字段
    "库存记录编号": "库存记录编号", "库存记录号": "库存记录编号",
    "在手": "在手数量", "在手数量": "在手数量",
    "可用": "可用数量", "可用数量": "可用数量",
    "冻结": "冻结数量", "冻结数量": "冻结数量",
    "库存数量": "库存数量", "库存总量": "库存数量", "总库存": "库存数量",
    # 生产领料字段
    "需求数量": "需求数量", "实际发料数量": "实际发料数量",
    "领料岗位": "领料岗位", "差异说明": "差异说明",
    # 设备维护字段
    "设备": "设备", "设备编号": "设备", "设备名称": "设备名称",
    "维护日期": "维护日期", "维护类型": "维护类型",
    "处理结果": "处理结果", "责任班组": "责任班组",
    # 资料元信息（仅用于分组边界，不单独产生关系）
    "资料编号": "资料编号", "记录日期": "记录日期", "资料性质": "资料性质",
    "业务部门": "业务部门",
}

# 兼容旧常量名：DOCX 表格解析使用同一受控别名集合。
DOCX_TABLE_HEADER_ALIASES = set(FIELD_ALIASES)


def canonical_field(text):
    """把字段标签归一为受控规范名；无法识别时返回 None。"""
    if not isinstance(text, str):
        return None
    stripped = text.strip().lstrip("-*").strip()
    return FIELD_ALIASES.get(stripped)


def _parse_field_line(line):
    """解析单行 "键=值" / "键：值" / "键  │  值"，键必须是受控字段。"""
    for separator in ("=", "：", DOCX_TABLE_COL_SEP, "│"):
        if separator not in line:
            continue
        key, value = line.split(separator, 1)
        canonical = canonical_field(key)
        value = value.strip()
        if canonical and value:
            return canonical, value
    return None


# 兼容旧函数名（DOCX 路径与既有测试均使用该名称）。
_parse_dox_table_row = _parse_field_line


def _extract_dox_table_relations(content, chunk_id, entity_fn, entities_by_kind):
    """从 DOCX 表格结构化文本中抽取业务关系。

    核心约束（同 B4.1 精神）：
    1. 必须依赖明确的表头语义和同一行字段映射 — 不得因实体共现建立关系
    2. 同一行内的 header-value 对才能建立 Fact — 跨行不得组合
    3. 无明确表头的表格不得产生猜测关系 — 保守策略，跳过
    4. 否定表达不能生成正向关系
    5. 每行独立处理，绝不跨行拼接

    返回 dict of fact_id -> fact_dict。
    """
    import re as re_mod

    facts = {}

    # 按行分割内容
    lines = content.splitlines()

    # 逐行处理，绝不跨行拼接
    # 先按空行分组，每个组代表一行的连续非空行
    current_row_fields = {}  # {字段名: 值} 用于累积当前行的字段
    in_row = False  # 是否正在处理一个行组

    for line in lines:
        line = line.strip()
        if not line:
            # 空行导致当前行结束，如果有累积的字段则处理
            if in_row and current_row_fields:
                _process_dox_row_fields(current_row_fields, chunk_id, entity_fn, entities_by_kind, facts)
            current_row_fields = {}
            in_row = False
            continue

        # 尝试解析单元格文本中的 "键=值" 格式
        result = _parse_dox_table_row(line)
        if result is None:
            # 非键值行：如果正处于一个行组中，可能是行结束的标记
            # 或者是其他文本，重置状态
            if in_row:
                # 看是否是行结束的信号
                # 非键值行可能表示当前行结束
                _process_dox_row_fields(current_row_fields, chunk_id, entity_fn, entities_by_kind, facts)
                current_row_fields = {}
                in_row = False
            continue

        # 成功解析为 (字段名, 值)
        field_name, field_value = result

        if field_name not in current_row_fields:
            current_row_fields[field_name] = field_value

        in_row = True

    # 处理最后一个组
    if in_row and current_row_fields:
        _process_dox_row_fields(current_row_fields, chunk_id, entity_fn, entities_by_kind, facts)

    return facts


_EMPTY_VALUES = {"无", "没有", "未提供", "无法确认", "不详", "N/A", "-", "—", ""}
_NEGATIVE_PREFIXES = ("不属于", "不在", "不是", "不存放", "不包含", "未", "非此")
# 广义单据标识（允许下划线等既有测试/资料写法）；仍要求来自受控字段。
_DOC_ID = re.compile(r"[A-Z][A-Z0-9_-]{2,}")


def _is_negative_value(value):
    """判断字段值是否明确表达否定；“不锈钢”这类普通名词不能被当成否定。"""
    stripped = str(value or "").strip()
    if stripped in _EMPTY_VALUES:
        return True
    return stripped.startswith(_NEGATIVE_PREFIXES)


def _add_fact(facts, chunk_id, subject_id, predicate, object_id):
    if not subject_id or not object_id or subject_id == object_id:
        return
    fact_key = stable_id("fact", f"{chunk_id}|{subject_id}|{predicate}|{object_id}")
    facts[fact_key] = {"id": fact_key, "subjectId": subject_id, "objectId": object_id,
                       "predicate": predicate, "chunkId": chunk_id}


def _entity_for(entity_fn, entities_by_kind, kind, value):
    value = str(value or "").strip()
    if not value:
        return None
    entity_id = entity_fn(kind, value)
    entities_by_kind.setdefault(kind, {})[value] = entity_id
    return entity_id


def _emit_record_facts(fields, chunk_id, entity_fn, entities_by_kind, facts):
    """把同一记录内的受控字段转换为 Fact。

    约束：
    - 只在同一条记录（同一字段组/同一表格行）内建立关系；
    - 必须有明确业务对象（批次/物料/单据/设备/维护记录）作锚点；
    - 不扫描普通文本，不做跨记录笛卡尔积。
    """
    fields = {canonical_field(key) or key: str(value).strip()
              for key, value in fields.items() if str(value).strip()}

    def value(name):
        raw = fields.get(name)
        return None if _is_negative_value(raw) else raw

    # 只接受符合字段语义的真实编号/编码，避免把定义说明或普通句子当成主键。
    batch = value("批次") if value("批次") and BATCH.fullmatch(value("批次")) else None
    material_name = value("物料")
    material_code = value("物料编码") if value("物料编码") and CODE.fullmatch(value("物料编码")) else None
    if not material_code and material_name and CODE.fullmatch(material_name):
        material_code, material_name = material_name, None
    location = value("库位") if value("库位") and LOCATION.fullmatch(value("库位")) else None
    issue_location = (value("发料库位") if value("发料库位") and LOCATION.fullmatch(value("发料库位"))
                      else None)
    record = value("记录编号") if value("记录编号") and ORDER.fullmatch(value("记录编号")) else None
    work_order = (value("生产工单") if value("生产工单") and ORDER.fullmatch(value("生产工单"))
                  else None)
    issue = value("领料单") if value("领料单") and ORDER.fullmatch(value("领料单")) else None
    business_doc = value("业务单据")
    if business_doc and not (ORDER.fullmatch(business_doc) or _DOC_ID.fullmatch(business_doc)):
        business_doc = None
    qc_doc = value("质检单") if value("质检单") and ORDER.fullmatch(value("质检单")) else None
    freeze_record = (value("冻结记录") if value("冻结记录") and ORDER.fullmatch(value("冻结记录"))
                     else None)
    status = value("状态")
    qc_result = value("质检结果")
    freeze_reason = value("冻结原因")
    device = value("设备") if value("设备") and CODE.fullmatch(value("设备")) else None
    device_name = value("设备名称")

    batch_id = _entity_for(entity_fn, entities_by_kind, "批次", batch) if batch else None
    # 有物料编码时以编码为物料主实体；物料名称作为附加信息保留。
    material_code_id = _entity_for(entity_fn, entities_by_kind, "物料", material_code) if material_code else None
    material_name_id = _entity_for(entity_fn, entities_by_kind, "物料", material_name) if material_name else None
    material_id = material_code_id or material_name_id
    location_id = _entity_for(entity_fn, entities_by_kind, "库位", location) if location else None
    issue_location_id = (_entity_for(entity_fn, entities_by_kind, "库位", issue_location)
                         if issue_location else None)
    record_id = _entity_for(entity_fn, entities_by_kind, "单据", record) if record else None
    work_order_id = _entity_for(entity_fn, entities_by_kind, "单据", work_order) if work_order else None
    issue_id = _entity_for(entity_fn, entities_by_kind, "单据", issue) if issue else None
    business_id = _entity_for(entity_fn, entities_by_kind, "单据", business_doc) if business_doc else None
    qc_id = _entity_for(entity_fn, entities_by_kind, "单据", qc_doc) if qc_doc else None
    freeze_record_id = (_entity_for(entity_fn, entities_by_kind, "单据", freeze_record)
                        if freeze_record else None)
    device_id = _entity_for(entity_fn, entities_by_kind, "设备", device) if device else None
    device_name_id = (_entity_for(entity_fn, entities_by_kind, "设备名称", device_name)
                      if device_name else None)

    # 库存/批次关系
    if batch_id and material_id:
        _add_fact(facts, chunk_id, batch_id, "属于物料", material_id)
    if batch_id and material_code_id and material_name_id and material_code_id != material_name_id:
        _add_fact(facts, chunk_id, batch_id, "物料名称", material_name_id)
    if batch_id and location_id:
        _add_fact(facts, chunk_id, batch_id, "存放于", location_id)
    if batch_id and business_id:
        _add_fact(facts, chunk_id, batch_id, "业务单据", business_id)
    if batch_id and qc_id:
        _add_fact(facts, chunk_id, batch_id, "质检单", qc_id)
    if qc_id and qc_result:
        _add_fact(facts, chunk_id, qc_id, "质检结果",
                  _entity_for(entity_fn, entities_by_kind, "质检结果", qc_result))
    if batch_id and freeze_record_id:
        _add_fact(facts, chunk_id, batch_id, "冻结记录", freeze_record_id)
    if batch_id and status:
        _add_fact(facts, chunk_id, batch_id, "状态",
                  _entity_for(entity_fn, entities_by_kind, "状态", status))
    if batch_id and freeze_reason:
        _add_fact(facts, chunk_id, batch_id, "冻结原因",
                  _entity_for(entity_fn, entities_by_kind, "异常原因", freeze_reason))
    source_number = value("来源编号")
    owner_subject = batch_id or material_id
    if owner_subject and source_number:
        _add_fact(facts, chunk_id, owner_subject, "来源编号",
                  _entity_for(entity_fn, entities_by_kind, "单据", source_number))

    # 生产领料关系（TXT/PDF 字段行）
    if issue_id and work_order_id:
        _add_fact(facts, chunk_id, issue_id, "对应工单", work_order_id)
    if record_id and issue_id:
        _add_fact(facts, chunk_id, record_id, "对应领料单", issue_id)
    order_subject = issue_id or work_order_id or record_id
    if order_subject and material_id:
        _add_fact(facts, chunk_id, order_subject, "涉及物料", material_id)
    if order_subject and issue_location_id:
        _add_fact(facts, chunk_id, order_subject, "发料库位", issue_location_id)

    # 数量指标：批次优先，其次领料/工单单据，最后落到物料。
    quantity_subject = batch_id or order_subject or material_id
    if quantity_subject:
        for field in ("在手数量", "可用数量", "冻结数量", "库存数量",
                      "需求数量", "实际发料数量"):
            raw = fields.get(field)
            if not raw or _is_negative_value(raw):
                continue
            metric_id = _entity_for(entity_fn, entities_by_kind, "库存指标",
                                    _quantity_metric_name(field, raw))
            _add_fact(facts, chunk_id, quantity_subject, field, metric_id)

    # 设备维护关系（Markdown 多列表格）
    maintenance_subject = record_id or device_id
    if maintenance_subject and device_id:
        _add_fact(facts, chunk_id, maintenance_subject, "维护设备", device_id)
    if maintenance_subject and device_name_id:
        _add_fact(facts, chunk_id, maintenance_subject, "设备名称", device_name_id)
    for field, kind in (("维护日期", "维护日期"), ("维护类型", "维护类型"),
                        ("处理结果", "处理结果"), ("责任班组", "班组")):
        raw = value(field)
        if maintenance_subject and raw:
            _add_fact(facts, chunk_id, maintenance_subject, field,
                      _entity_for(entity_fn, entities_by_kind, kind, raw))

    # 物料名称单独成关系（无批次时也能从物料编码找到名称）
    if material_code_id and material_name_id and material_code_id != material_name_id:
        _add_fact(facts, chunk_id, material_code_id, "名称为", material_name_id)
    if order_subject and material_name_id and not material_code_id:
        _add_fact(facts, chunk_id, order_subject, "涉及物料", material_name_id)


def _process_dox_row_fields(fields, chunk_id, entity_fn, entities_by_kind, facts):
    """兼容旧入口：DOCX 字段行统一走 _emit_record_facts。"""
    _emit_record_facts(fields, chunk_id, entity_fn, entities_by_kind, facts)


def _extract_field_line_relations(content, chunk_id, entity_fn, entities_by_kind):
    """按连续字段组解析 "字段：值" / "字段=值" / "键 │ 值" 记录。

    空行或非字段行结束当前记录，绝不跨记录组合。
    """
    facts = {}
    current = {}

    def flush():
        nonlocal current
        if current:
            _emit_record_facts(current, chunk_id, entity_fn, entities_by_kind, facts)
        current = {}

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("|"):
            flush()
            continue
        parsed = _parse_field_line(line)
        if parsed is None:
            flush()
            continue
        key, field_value = parsed
        current.setdefault(key, field_value)
    flush()
    return facts


# 多列设备维护表格的无表头续块使用固定列序（与资料实际表头一致）。
_MAINTENANCE_COLUMNS = ("记录编号", "设备", "设备名称", "维护日期",
                        "维护类型", "处理结果", "责任班组")


def _extract_table_relations(content, chunk_id, entity_fn, entities_by_kind):
    """解析 Markdown 管道表格：按表头映射列，逐行独立建立关系。

    支持表头不重复出现在后续 chunk 的情况：当行宽为 7 且首列是维护记录
    编号、次列是设备编码时，使用资料本身的固定维护列序，不跨行关联。
    """
    facts = {}
    rows = []
    header = None

    def flush():
        nonlocal rows, header
        if not rows:
            header = None
            return
        for cells in rows:
            if len(cells) != len(header):
                continue
            record = {header[index]: cells[index] for index in range(len(header))}
            _emit_record_facts(record, chunk_id, entity_fn, entities_by_kind, facts)
        rows, header = [], None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            flush()
            continue
        cells = [part.strip().replace("**", "").replace("`", "")
                 for part in line.strip().strip("|").split("|")]
        if not any(cells):
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells if cell):
            continue
        mapped = [canonical_field(cell) for cell in cells]
        if sum(1 for item in mapped if item) >= 2:
            flush()
            header = mapped
            continue
        if header:
            rows.append(cells)
            continue
        # 无表头续块：只接受资料中真实的维护表结构。
        if (len(cells) == len(_MAINTENANCE_COLUMNS)
                and re.fullmatch(r"MT\d{9,16}", cells[0])
                and CODE.fullmatch(cells[1])):
            flush()
            header = list(_MAINTENANCE_COLUMNS)
            rows.append(cells)
    flush()
    return facts


def _extract_pdf_layout_relations(content, chunk_id, entity_fn, entities_by_kind):
    """解析 PDF 抽取后的“每单元格一行”布局。

    两种形态：
    1. 字段名与值交替出现（字段名、值、字段名、值 ...）；
    2. 一行连续表头后，按表头列数循环填充各记录的值。
    只在同一表头/同一记录内组合，不做跨记录关联。
    """
    facts = {}
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    pending = {}

    def flush_pending():
        nonlocal pending
        if pending:
            _emit_record_facts(pending, chunk_id, entity_fn, entities_by_kind, facts)
        pending = {}

    index = 0
    while index < len(lines):
        label = canonical_field(lines[index])
        next_label = canonical_field(lines[index + 1]) if index + 1 < len(lines) else None

        if label and next_label:
            flush_pending()
            header = []
            while index < len(lines) and canonical_field(lines[index]):
                header.append(canonical_field(lines[index]))
                index += 1
            values = []
            while index < len(lines) and not canonical_field(lines[index]):
                if lines[index].startswith(("页脚", "备注", "字段说明", "#")):
                    break
                values.append(lines[index])
                index += 1
            width = len(header)
            for start in range(0, len(values) - width + 1, width):
                record = {header[offset]: values[start + offset] for offset in range(width)}
                _emit_record_facts(record, chunk_id, entity_fn, entities_by_kind, facts)
            continue

        if label and index + 1 < len(lines) and not next_label:
            pending[label] = lines[index + 1]
            index += 2
            continue

        flush_pending()
        index += 1

    flush_pending()
    return facts


def stable_id(kind, value):
    return hashlib.sha256(f"{kind}\0{value}".encode()).hexdigest()


def code_kind(code):
    """问题侧编码类型：与图谱侧前缀规则保持一致。

    未识别的连字符编码仍回退为“物料”，保持既有问题实体映射兼容；
    已识别的单据/设备/库区不再被当成物料。
    """
    if code.startswith("ZONE-"):
        return "库区"
    if code.startswith("EQ-"):
        return "设备"
    return "物料"


def _classify_code(code, content="", start=0, end=0):
    """按单据/库位/设备/物料/库区的明确语义分类编码，避免一律归为物料。"""
    if LOCATION.fullmatch(code):
        return "库位"
    if ORDER.fullmatch(code):
        return "单据"
    if code.startswith("ZONE-"):
        return "库区"
    if code.startswith("EQ-"):
        return "设备"
    if code.startswith("MAT-"):
        return "物料"
    if content and (start or end):
        window = content[max(0, start - 24):end + 24]
        if any(label in window for label in ("设备编号", "设备名称", "维护设备", "设备")):
            return "设备"
        if any(label in window for label in ("单据", "入库单", "质检单", "领料单", "工单",
                                             "记录编号", "冻结记录")):
            return "单据"
        if any(label in window for label in ("物料编码", "物料名称", "物料")):
            return "物料"
        if any(label in window for label in ("库位", "发料库位", "存放位置")):
            return "库位"
    return "物料"


def _quantity_metric_name(field, value):
    """库存指标实体名规范化：数值与单位分开保留，缺省单位按“件”归一。

    100 与 100 件得到同一指标节点；100 件与 100 箱仍是不同节点。
    原始数字和单位仍可从 Fact 的来源 chunk 追溯。
    """
    text = str(value or "").strip()
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([^\s\d]+)?", text)
    if not match:
        return f"{field} {text}"
    number = match.group(1)
    unit = (match.group(2) or "件").strip()
    return f"{field} {number} {unit}"


def signature(document):
    return stable_id(EXTRACTOR_VERSION, "|".join(str(document[key]) for key in (
        "id", "version", "file_name", "library", "role_code", "owner")))


def _has_negation_before(text, keyword, neg_keywords=("不", "无", "没有")):
    """Check if a negation word directly precedes the relationship keyword.

    We look for neg_keywords immediately before the keyword in the text,
    rather than globally scanning the whole text, to avoid false skipping.
    """
    kw_pos = text.find(keyword)
    if kw_pos < 0:
        return False
    before_start = max(0, kw_pos - 10)
    before_text = text[before_start:kw_pos]
    for neg in neg_keywords:
        if neg in before_text:
            return True
    return False


def _extract_ordinary_text_relations(content, chunk_id, entity_fn, entities_by_kind):
    """按句/分句抽取明确关系，主语锚定在同一句内，避免整块误配。

    约束：
    - 只有出现显式关系词才建立关系；
    - 主语必须是同句内的批次/单据，不能拿同一 chunk 里其他编号顶替；
    - 一句内多个编号时按关系词位置就近取对象，不做笛卡尔积；
    - 否定词直接修饰关系词时跳过。
    """
    facts = {}

    def add(predicate, subject_kind, subject_name, object_kind, object_name):
        subject_id = _entity_for(entity_fn, entities_by_kind, subject_kind, subject_name)
        object_id = _entity_for(entity_fn, entities_by_kind, object_kind, object_name)
        _add_fact(facts, chunk_id, subject_id, predicate, object_id)

    for raw_sentence in re.split(r"[。；;\n]+", content):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        batches = BATCH.findall(sentence)
        batch = batches[0] if len(batches) == 1 else None
        locations = LOCATION.findall(sentence)

        if "对应物料" in sentence or "为物料" in sentence:
            keyword = "对应物料" if "对应物料" in sentence else "为物料"
            if _has_negation_before(sentence, keyword) or not batch:
                continue
            after = sentence.split(keyword, 1)[-1]
            material = next((code for code in CODE.findall(after)
                             if not LOCATION.fullmatch(code)), None)
            if material:
                add("属于物料", "批次", batch, "物料", material)
            name_match = re.search(r"物料名称为([^\s，,。；;]+)", sentence)
            if name_match:
                # 物料名称与物料编码都指向“物料”实体类型，避免同一名称生成两个节点。
                add("物料名称", "批次", batch, "物料", name_match.group(1))

        for keyword in ("存放于", "位于"):
            if keyword in sentence and not _has_negation_before(sentence, keyword):
                if batch and locations:
                    add("存放于", "批次", batch, "库位", locations[0])
                break

        if ("关联入库单" in sentence or "关联单据" in sentence) \
                and not _has_negation_before(sentence, "关联"):
            target = ORDER.search(sentence)
            if batch and target:
                add("业务单据", "批次", batch, "单据", target.group(0))

        if "冻结记录" in sentence:
            segment = sentence.split("冻结记录", 1)[-1]
            target = ORDER.search(segment)
            if batch and target:
                add("冻结记录", "批次", batch, "单据", target.group(0))

        if "记录了" in sentence and "物料" in sentence \
                and not _has_negation_before(sentence, "记录了"):
            doc = ORDER.search(sentence)
            material = next((code for code in CODE.findall(sentence.split("物料", 1)[-1])
                             if not LOCATION.fullmatch(code)), None)
            if doc and material:
                add("关联单据", "单据", doc.group(0), "物料", material)

    return facts


def extract_graph(document, source_chunks):
    """从文档块列表中抽取实体和关系图。

    source_chunks: list of {"id": chunk_id, "documentId": doc_id, "version": doc_version,
                         "location": source_location, "text": content}
    """
    entities, mentions, facts, chunks = {}, {}, {}, []

    def entity(kind, name):
        name = name.strip()
        key = stable_id(kind, name)
        entities[key] = {"id": key, "name": name, "type": kind}
        return key

    def mention(chunk_id, kind, name):
        key = entity(kind, name)
        mentions[(chunk_id, key)] = {"chunkId": chunk_id, "entityId": key}
        return key

    def fact(chunk_id, subject, predicate, target):
        if subject == target:
            return
        key = stable_id("fact", f"{chunk_id}|{subject}|{predicate}|{target}")
        facts[key] = {"id": key, "subjectId": subject, "objectId": target,
                      "predicate": predicate, "chunkId": chunk_id}

    # Map from kind -> {name -> entity_id}, for cross-chunk resolution tracking
    entities_by_kind = {}

    for position, source in enumerate(source_chunks):
        content = source["content"]
        chunk_id = stable_id("chunk", f"{document['id']}:{document['version']}:{position}")
        chunks.append({"id": chunk_id, "documentId": document["id"], "version": document["version"],
                       "location": source["location"], "text": content})

        # Step 1: 实体和 mention 提取（跨所有文本类型）
        for kind, names in TERMS.items():
            for name in names:
                if name in content:
                    mention(chunk_id, kind, name)
        for pattern, kind in ((BATCH, "批次"), (LOCATION, "库位"), (ORDER, "单据")):
            for name in set(pattern.findall(content)):
                mention(chunk_id, kind, name)
        seen_codes = set()
        for match in CODE.finditer(content):
            code = match.group(0)
            if code in seen_codes or LOCATION.fullmatch(code):
                continue
            seen_codes.add(code)
            kind = _classify_code(code, content, match.start(), match.end())
            mention(chunk_id, kind, code)
        for name, code in ALIAS.findall(content):
            if not LOCATION.fullmatch(code):
                position = content.find(code)
                kind = _classify_code(code, content, position, position + len(code))
                fact(chunk_id, mention(chunk_id, kind, name), "标识为", mention(chunk_id, kind, code))

        # Step 2: Markdown table relationship extraction (existing)
        # Relationships below require a structured record, not merely co-occurrence.
        rows = {}
        for line in content.splitlines():
            if not line.strip().startswith("|"):
                continue
            columns = [part.strip().replace("**", "").replace("`", "")
                       for part in line.strip().strip("|").split("|")]
            if len(columns) == 2 and columns[0] not in {"项目", "---", ""}:
                rows[columns[0]] = columns[1]
        had_table = bool(rows)
        if had_table:
            record = "\n".join(rows.values())
            batches = set(BATCH.findall(record))
            material_fields = "\n".join(value for key, value in rows.items() if "物料" in key)
            materials = {code for code in CODE.findall(material_fields) if not LOCATION.fullmatch(code) and code_kind(code) == "物料"}
            batch_id = entity("批次", next(iter(batches))) if len(batches) == 1 else None
            material_id = entity("物料", next(iter(materials))) if len(materials) == 1 else None
            subject = batch_id or material_id
            if batch_id and material_id:
                fact(chunk_id, batch_id, "属于物料", material_id)
            if subject:
                locations = set(LOCATION.findall("\n".join(value for key, value in rows.items()
                                                   if "库位" in key)))
                if len(locations) == 1:
                    fact(chunk_id, subject, "存放于", entity("库位", next(iter(locations))))
                for key, value in rows.items():
                    if key in {"在手数量", "可用数量", "冻结数量", "库存数量"} and re.fullmatch(
                            r"-?\d+(?:\.\d+)?", value.strip()):
                        fact(chunk_id, subject, key, entity("库存指标",
                                                             _quantity_metric_name(key, value)))
                    if any(label in key for label in ("数量", "库存", "账面", "盘点数", "实盘")):
                        for metric, number in NUMBER.findall(value):
                            fact(chunk_id, subject, metric + "数量",
                                 entity("库存指标", _quantity_metric_name(metric + "数量", number)))
                    if key == "冻结原因" and len(value) <= 120:
                        fact(chunk_id, subject, "冻结原因", entity("异常原因", value))
                    if key in {"库存状态", "单据状态"} and len(value) <= 40:
                        fact(chunk_id, subject, "状态", entity("状态", value))
                if subject:
                    for field, aliases in (
                        ("冻结记录", {"冻结记录", "冻结记录编号"}),
                        ("业务单据", {"业务单据", "来源单据", "单据编号"}),
                        ("来源编号", {"来源编号", "来源单号", "来源单据编号"}),
                    ):
                        value = next((value.strip() for key, value in rows.items()
                                      if key in aliases and value.strip()), "")
                        if value and value not in {"无", "没有", "未提供", "无法确认", "不详", "N/A", "-"}:
                            fact(chunk_id, subject, field, entity("单据", value))

        # Step 3: 字段行结构化关系（DOCX key=value / 纵向表 / TXT 字段清单）
        field_facts = _extract_field_line_relations(content, chunk_id, entity, entities_by_kind)
        for f_key, f_val in field_facts.items():
            facts.setdefault(f_key, f_val)

        # Step 4: Markdown 多列表格（逐行建立关系，表头/固定维护列序）
        table_facts = _extract_table_relations(content, chunk_id, entity, entities_by_kind)
        for f_key, f_val in table_facts.items():
            facts.setdefault(f_key, f_val)

        # Step 5: PDF “每单元格一行”布局（字段/值交替、表头+值块）
        layout_facts = _extract_pdf_layout_relations(content, chunk_id, entity, entities_by_kind)
        for f_key, f_val in layout_facts.items():
            facts.setdefault(f_key, f_val)

        # Step 6: 普通文本显式关系（按句锚定主语，禁止共现推断）
        ordinary_facts = _extract_ordinary_text_relations(content, chunk_id, entity, entities_by_kind)
        for f_key, f_val in ordinary_facts.items():
            facts.setdefault(f_key, f_val)

    # 同一文档内，重叠 chunk 可能重复同一行，导致相同 subject/predicate/object
    # 生成多个 Fact。这里按语义键在“单文档内”去重；不同文档仍分别保留来源。
    unique_facts = {}
    for item in facts.values():
        key = (item["subjectId"], item["predicate"], item["objectId"])
        unique_facts.setdefault(key, item)

    return {
        "document": {"id": document["id"], "version": document["version"],
                     "fileName": document["file_name"], "library": "role" if document["role_code"] else document["library"],
                     "roleCode": document["role_code"], "signature": signature(document)},
        "entities": list(entities.values()), "chunks": chunks,
        "mentions": list(mentions.values()), "facts": list(unique_facts.values()),
    }