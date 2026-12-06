"""Bounded result-package validation and fixed task-kit distribution."""
from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import unicodedata
import uuid
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED, BadZipFile

from jsonschema import Draft202012Validator
from .production_kit.tools import gareader_toolkit as kit, source_checks, reference_integrity, document_profiles
from .media_sandbox import inspect_media, SandboxError

KIT_ROOT = Path(__file__).resolve().parent/'production_kit'
KIT_VERSION = document_profiles.VERSION
MAX_PACKAGE = 200 * 1024**2
MAX_TOTAL = 600 * 1024**2
MAX_SOURCE = 150 * 1024**2
MAX_FILE = 50 * 1024**2
MAX_FILES = 2000
MAX_JSON_NODES = 250_000
MAX_JSON = 16 * 1024**2
TASK_START = '请按压缩包内的包类型和说明处理原文，返回可上传 GAReader 的成品 ZIP。'
ROOT_FILES = {'manifest.json', 'article.json', 'preview.html', 'preview.css', 'quality/report.json'}


class PackageError(ValueError):
    def __init__(self, code, message, *, path='', unit_id=None, source_locator=None, fix=None):
        self.issue = {
            'code': code, 'severity': 'blocker', 'path': path[:240],
            'unit_id': unit_id, 'source_locator': source_locator,
            'message': message[:600],
            'suggested_fix': fix or '按标出的文件或内容单元局部修复，保留原文件及未改内容的稳定 ID，再重新构建成品包。',
        }
        super().__init__(f'{code}：{message}')


def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''):
            digest.update(block)
    return digest.hexdigest()


def safe_name(name):
    try:
        key = kit.safe_path(name)
    except kit.Invalid:
        raise PackageError('PKG_PATH', '文件路径不安全或不符合跨平台规则。')
    # Normalization must not disguise a separator, device name, or dot segment.
    normalized = unicodedata.normalize('NFKC', name)
    try:
        kit.safe_path(normalized)
    except kit.Invalid:
        raise PackageError('PKG_PATH', '规范化后的文件路径不安全。')
    if any(char in name for char in '<>"|?*'):
        raise PackageError('PKG_PATH', '文件名包含 Windows 不支持的字符。')
    return key


def allowed(name):
    return name in ROOT_FILES or (
        name.startswith('sources/') and Path(name).suffix.lower() in {'.pdf', '.docx'}
    ) or (
        name.startswith('assets/') and Path(name).suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}
    )


def remove_private_directory(folder, expected_root):
    original = Path(folder)
    folder, root = original.resolve(), Path(expected_root).resolve()
    if folder == root or not folder.is_relative_to(root) or original.is_symlink() or original.is_junction():
        raise ValueError('Refusing to remove a directory outside its staging root.')
    if folder.exists():
        shutil.rmtree(folder)


def preflight_directory(path):
    """Bound central-directory allocation before zipfile constructs its entries."""
    size = Path(path).stat().st_size
    with Path(path).open('rb') as stream:
        stream.seek(max(0,size-65557))
        tail = stream.read(65557)
    offset = tail.rfind(b'PK\x05\x06')
    if offset < 0 or len(tail)-offset < 22:
        raise PackageError('PKG_ZIP','压缩包缺少完整目录。')
    _,disk,central_disk,disk_count,count,central_size,central_offset,comment = struct.unpack_from('<4s4H2IH',tail,offset)
    if len(tail)-offset != 22+comment or disk or central_disk or disk_count != count:
        raise PackageError('PKG_ZIP','不支持分卷压缩包或异常目录。')
    if count > MAX_FILES or central_size > 4*1024**2:
        raise PackageError('PKG_LIMIT','压缩包目录或文件数量超限。')
    if central_offset+central_size > size-(len(tail)-offset):
        raise PackageError('PKG_ZIP','压缩包目录位置无效。')


def unpack_result(archive_path, destination, progress=None):
    """Stream a new, exclusive directory. Never trust header sizes alone."""
    archive_path, destination = Path(archive_path), Path(destination)
    if archive_path.stat().st_size > MAX_PACKAGE:
        raise PackageError('PKG_LIMIT', '成品压缩包不能超过 200 MiB。')
    if destination.exists():
        raise PackageError('PKG_STATE', '暂存目录已存在，请重新开始本次上传。')
    preflight_directory(archive_path)
    destination.mkdir(parents=True)
    names = {}
    try:
        with ZipFile(archive_path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES:
                raise PackageError('PKG_LIMIT', '压缩包中的文件不能超过 2000 个。')
            if any(i.filename in {'task.json', 'START_HERE.md'} for i in entries):
                raise PackageError('PKG_TASK', '这是制作任务包，请上传 AI 输出的论文成品。',
                                   fix='把任务包交给 AI 处理，取回以 .gareader.zip 结尾的结果包后再上传。')
            declared_total = 0
            for info in entries:
                name = info.filename
                key = safe_name(name)
                if info.orig_filename != name or info.is_dir():
                    raise PackageError('PKG_PATH', '结果包不能包含目录成员或截断的文件名。')
                if key in names:
                    raise PackageError('PKG_DUPLICATE', '压缩包包含重复、大小写或 Unicode 冲突的文件名。', path=name)
                mode = stat.S_IFMT(info.external_attr >> 16)
                if mode not in {0, stat.S_IFREG}:
                    raise PackageError('PKG_SPECIAL', '压缩包不能包含链接、设备或其它特殊文件。', path=name)
                if info.flag_bits & 1 or info.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                    raise PackageError('PKG_ENCRYPTED', '不支持加密压缩包或此压缩算法。', path=name)
                if not allowed(name):
                    raise PackageError('PKG_FILE', '成品包包含协议以外的文件；不接受脚本、指令、Schema 或嵌套 ZIP。', path=name)
                limit = MAX_SOURCE if name.startswith('sources/') else MAX_FILE
                declared_total += info.file_size
                if info.file_size > limit or declared_total > MAX_TOTAL:
                    raise PackageError('PKG_LIMIT', '压缩包展开大小超过允许范围。', path=name)
                names[key] = name
            if progress:progress.stage('解包与安全检查',len(names))
            for key, name in names.items():
                for parent in PurePosixPath(key).parents:
                    if str(parent) in names:
                        raise PackageError('PKG_PATH', '压缩包中的文件与目录路径冲突。', path=name)
            total = 0
            for index, info in enumerate(entries,1):
                path = destination.joinpath(*PurePosixPath(info.filename).parts)
                if not path.resolve().is_relative_to(destination.resolve()):
                    raise PackageError('PKG_PATH', '文件路径超出暂存目录。')
                path.parent.mkdir(parents=True, exist_ok=True)
                limit = MAX_SOURCE if info.filename.startswith('sources/') else MAX_FILE
                size = 0
                with archive.open(info) as source, path.open('xb') as target:
                    while True:
                        block = source.read(1024**2)
                        if not block:
                            break
                        size += len(block)
                        total += len(block)
                        if size > limit or size > info.file_size or total > MAX_TOTAL:
                            raise PackageError('PKG_LIMIT', '文件实际展开大小超限。', path=info.filename)
                        target.write(block)
                if size != info.file_size:
                    raise PackageError('PKG_SIZE', '文件实际大小与目录记录不符。', path=info.filename)
                if progress:progress.tick('解包与安全检查',index,len(entries))
        return set(names.values())
    except Exception as error:
        remove_private_directory(destination, destination.parent)
        if isinstance(error, PackageError):
            raise
        if isinstance(error, (BadZipFile, RuntimeError, NotImplementedError, EOFError)):
            raise PackageError('PKG_ZIP', '压缩包损坏或无法完整读取。') from error
        raise


def read_json(path):
    path = Path(path)
    if path.stat().st_size > MAX_JSON:
        raise PackageError('JSON_LIMIT','单个 JSON 文件不能超过 16 MiB。',path=path.name)
    data = path.read_bytes()
    # Limit nesting and tokens before building the object tree. Quoted braces
    # and escaped quotes are data and do not affect these structural budgets.
    quoted = escaped = False
    depth = tokens = 0
    for byte in data:
        if quoted:
            if escaped: escaped = False
            elif byte == 92: escaped = True
            elif byte == 34: quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (123,91):
            depth += 1
            tokens += 1
        elif byte in (125,93):
            depth -= 1
        elif byte in (44,58):
            tokens += 1
        if depth > 48 or tokens > MAX_JSON_NODES:
            raise PackageError('JSON_LIMIT','结构化内容层级或节点数超限。',path=path.name)
    try:
        value = kit.strict_json(data, path.name)
    except (kit.Invalid, RecursionError):
        raise PackageError('JSON_INVALID', 'JSON 格式、重复字段或数值不合法。', path=Path(path).name)
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if count > MAX_JSON_NODES or depth > 48:
            raise PackageError('JSON_LIMIT', '结构化内容层级或节点数超限。', path=Path(path).name)
        if isinstance(item, dict):
            pending.extend((v, depth+1) for v in item.values())
            pending.extend((k, depth+1) for k in item)
        elif isinstance(item, list):
            pending.extend((v, depth+1) for v in item)
        elif isinstance(item, str):
            if len(item) > 2_000_000:
                raise PackageError('JSON_LIMIT', '单个文字字段过长。', path=path.name)
            if any(0xd800 <= ord(char) <= 0xdfff for char in item):
                raise PackageError('JSON_INVALID','文字含无效 Unicode 字符。',path=path.name)
        elif isinstance(item,float) and not math.isfinite(item):
            raise PackageError('JSON_INVALID','数值必须为有限值。',path=path.name)
    return value


def check_schema(value, schema_name, filename, article=None):
    schema = json.loads((KIT_ROOT/'schemas'/schema_name).read_text(encoding='utf-8'))
    error = next(Draft202012Validator(schema).iter_errors(value), None)
    if error is None:
        return
    parts = list(error.absolute_path)
    uid, locator = None, None
    if article and len(parts) >= 2 and parts[0] == 'units' and isinstance(parts[1], int):
        unit = article['units'][parts[1]]
        if isinstance(unit, dict):
            uid = unit.get('id')
            locator = unit.get('source_refs', [])
    path = filename + ('/' + '/'.join(map(str, parts)) if parts else '')
    raise PackageError('SCHEMA', '内容不符合固定格式：'+error.message[:400],
                       path=path, unit_id=uid, source_locator=locator)


class FileBytes(Mapping):
    """The reference semantic validator gets lazy file bytes, not a 600 MiB dict."""
    def __init__(self, folder, names):
        self.folder, self.names = Path(folder), set(names)

    def __iter__(self):
        return iter(self.names)

    def __len__(self):
        return len(self.names)

    def __getitem__(self, name):
        if name not in self.names:
            raise KeyError(name)
        return self.folder.joinpath(*PurePosixPath(name).parts).read_bytes()


def validate_result(folder, names, scratch_root, progress=None):
    folder = Path(folder)
    if not ROOT_FILES.issubset(names):
        raise PackageError('PKG_REQUIRED', '缺少 article、manifest、质量记录或离线预览文件。')
    if progress:progress.stage('检查固定格式 · 处理中')
    manifest = read_json(folder/'manifest.json')
    article = read_json(folder/'article.json')
    report = read_json(folder/'quality/report.json')
    check_schema(manifest, 'manifest.schema.json', 'manifest.json')
    check_schema(article, 'article.schema.json', 'article.json', article)
    check_schema(report, 'report.schema.json', 'quality/report.json')
    if progress:progress.done('固定格式检查通过')
    listed = {}
    for item in manifest['files']:
        name = item['path']
        key = safe_name(name)
        if key in listed or name == 'manifest.json':
            raise PackageError('MANIFEST_FILES', '清单含重复文件或列入了自身。', path=name)
        listed[key] = item
    if {item['path'] for item in listed.values()} != set(names)-{'manifest.json'}:
        raise PackageError('MANIFEST_FILES', '清单与压缩包中的实际文件不一致。')
    if progress:progress.stage('核对清单文件',len(listed))
    for index, item in enumerate(listed.values(),1):
        path = folder.joinpath(*PurePosixPath(item['path']).parts)
        if path.stat().st_size != item['bytes'] or sha_file(path) != item['sha256']:
            raise PackageError('MANIFEST_HASH', '文件大小或 SHA-256 与清单不一致。', path=item['path'])
        if progress:progress.tick('核对清单文件',index,len(listed))
    if progress:progress.done('文件清单已核对');progress.stage('检查正文结构 · 处理中')
    try:
        kit.validate_content(FileBytes(folder, names))
        document_profiles.validate_manifest(article, manifest, kit.fail)
    except (kit.Invalid, RecursionError) as error:
        code, _, detail = str(error).partition(':')
        uid = next((u['id'] for u in article['units'] if u['id'] == detail.strip().split(' ')[0]), None)
        unit = next((u for u in article['units'] if u['id'] == uid), {})
        raise PackageError(code if re.fullmatch('[A-Z_]+', code) else 'CONTENT',
                           '内容结构检查未通过：'+detail.strip()[:400], path='article.json',
                           unit_id=uid, source_locator=unit.get('source_refs'))
    if not article['is_demo'] and report['coverage']['status'] != 'checked':
        raise PackageError('COVERAGE', '真实论文尚未完成全文范围核对。', path='quality/report.json/coverage')
    if len(article['units']) > 20_000 or len(article['sources']) > 50:
        raise PackageError('CONTENT_LIMIT', '内容单元或来源文件数量超限。')
    text_integrity = reference_integrity.inspect_article(article,
        progress=(lambda done,total: progress.tick('检查参考文献文本',done,total)) if progress else None)
    if progress:progress.done('正文结构与文本检查完成');progress.stage('隔离检查原文与图片 · 处理中')
    media_paths = {name: folder.joinpath(*PurePosixPath(name).parts)
                   for name in names if name.startswith(('sources/', 'assets/'))}
    try:
        media = inspect_media(media_paths, scratch_root)['items']
    except SandboxError as error:
        raise PackageError('SOURCE_PARSE', str(error),
                           fix='确认原文件可正常打开且未加密。若提示隔离环境失败，请先修复本机解析环境。')
    if progress:progress.done('原文与图片解析完成');progress.stage('核对来源与覆盖范围 · 处理中')
    try:
        warnings = source_checks.validate_sources(article, report, media)
    except source_checks.SourceCheckError as error:
        issue = error.issue
        raise PackageError(issue['code'], issue['message'], path=issue['path'],
                           unit_id=issue['unit_id'], source_locator=issue['source_locator'],
                           fix=issue['suggested_fix']) from error
    try:
        kit.equation_notes.validate_media(article, media, kit.fail)
    except kit.Invalid as error:
        raise PackageError('EQUATION_NOTE_SOURCE', str(error), path='article.json') from error
    warnings.extend(text_integrity['warnings'])
    for issue in report['issues']:
        warnings.append({'code': issue['code'], 'message': issue['message'], 'unit_id': issue['unit_id']})
    if article['is_demo']:
        warnings.append({'code': 'DEMO', 'message': '这是原创格式演示材料，不是已发表论文。发布后仍会保留示例标识。'})
    if article['scope']['kind'] == 'explicit_partial':
        warnings.append({'code': 'PARTIAL', 'message': '这是明确限定范围的内容：'+article['scope']['description']})
    primary = next(s for s in article['sources'] if s['role'] == 'primary')
    if progress:progress.done('来源与覆盖范围检查完成')
    return {
        'article': article, 'report': report, 'media': media,
        'warnings': warnings, 'text_integrity': text_integrity, 'source_sha256': primary['sha256'],
        'content_identity': hashlib.sha256(json.dumps(article, ensure_ascii=False, sort_keys=True,
                                                     separators=(',', ':')).encode()).hexdigest(),
        'package_hashes': {name: sha_file(folder.joinpath(*PurePosixPath(name).parts)) for name in names},
    }


def kit_files():
    """Only shipped, reviewed distribution directories enter a task ZIP."""
    top = {'README.md', 'AGENTS.md', 'START_HERE.md', 'TASK_START.txt', 'requirements.txt'}
    prefixes = ('rules/', 'schemas/', 'templates/', 'tools/', 'examples/')
    files = []
    for path in sorted(KIT_ROOT.rglob('*')):
        if path.is_symlink():
            raise PackageError('KIT_STATE', '固定制作材料出现符号链接，停止打包。')
        if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
            continue
        name = path.relative_to(KIT_ROOT).as_posix()
        if name in top or name.startswith(prefixes):
            files.append((name, path))
    return files


def write_kit_file(archive, name, path, document_type):
    if name in {'README.md', 'START_HERE.md'}:
        selected = document_profiles.profile(document_type)
        header = (f"# 本包类型：{selected['label']}翻译包\n\n"
                  f"document_type={document_type}。按 {selected['rules']} 执行。{selected['instructions']}\n"
                  "将本包 document_type 写入 article.json 和 manifest.json。\n\n")
        archive.writestr(name, header+path.read_text('utf-8'))
    else:
        archive.write(path, name)


def build_task(source, original_filename, destination, task_id=None, progress=None, document_type='paper'):
    document_type = document_profiles.document_type(document_type)
    source, destination = Path(source), Path(destination)
    if source.suffix.lower() not in {'.pdf', '.docx'} or source.stat().st_size > MAX_SOURCE:
        raise PackageError('TASK_TYPE', '原文仅支持不超过 150 MiB 的 PDF 或 DOCX。')
    if progress:progress.stage('核对原文哈希 · 处理中')
    safe_source = 'input/original'+source.suffix.lower()
    task = {
        'task_type': 'gareader.production-task', 'kit_version': KIT_VERSION,
        'document_type': document_type, 'translation_profile': document_profiles.profile(document_type),
        'task_id': str(task_id or uuid.uuid4()), 'language_hint': 'auto', 'scope': 'full',
        'entrypoint': 'START_HERE.md', 'request': TASK_START,
        'tag_vocabulary': {'path': 'rules/tag-vocabulary.json', 'version': '2026.10.1', 'max_tags': 5},
        'inputs': [{'path': safe_source, 'original_filename': original_filename[:240],
                    'sha256': sha_file(source), 'role': 'primary'}],
    }
    files=kit_files()
    if progress:progress.done('原文哈希已核对');progress.stage('写入任务包文件',len(files)+2)
    with ZipFile(destination, 'x', compression=ZIP_DEFLATED) as archive:
        for index,(name,path) in enumerate(files,1):
            write_kit_file(archive,name,path,document_type)
            if progress:progress.tick('写入任务包文件',index,len(files)+2)
        archive.write(source, safe_source)
        if progress:progress.tick('写入任务包文件',len(files)+1,len(files)+2)
        archive.writestr('task.json', json.dumps(task, ensure_ascii=False, indent=2)+'\n')
    if progress:progress.done('任务包文件已写入')
    return task


def build_empty_kit(destination, document_type='paper'):
    document_type = document_profiles.document_type(document_type)
    with ZipFile(destination, 'x', compression=ZIP_DEFLATED) as archive:
        for name, path in kit_files():
            write_kit_file(archive, name, path, document_type)
        archive.writestr('document-profile.json', json.dumps(document_profiles.profile(document_type), ensure_ascii=False, indent=2))
        archive.writestr('README_通用材料.txt', '通用制作材料不含原文。在网站选择 PDF/DOCX，可直接下载含原文件的完整任务包。\n')


def repair_report(error):
    return {
        'format': 'gareader.repair', 'version': '1.0', 'issues': [error.issue],
        'instructions': '按 issues 逐项局部修复；保留原文件 SHA-256、document_key 和未变 unit_id，重新构建、校验并打包。',
    }
