"""Authenticated v5 staging, frozen snapshots and atomic publication."""
from datetime import timedelta
import json
from pathlib import Path
import shutil
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .forms import StandardMetadataForm
from .media_sandbox import inspect_media, SandboxError
from .models import MaterialType, Paper, PaperRevision, Preparation
from .result_packages import (
    MAX_PACKAGE, MAX_SOURCE, PackageError, build_task, unpack_result, validate_result,
    repair_report, sha_file, remove_private_directory, read_json,
)
from .standard_articles import build_snapshot
from .production_kit.tools import reference_integrity, document_profiles


def refresh_reference_review(preparation):
    """Recheck a cached receipt on explicit re-import, without changing its paper."""
    if preparation.validation.get('text_integrity', {}).get('version') == reference_integrity.VERSION:
        return
    folder = verify_snapshot(preparation)
    review = reference_integrity.inspect_article(read_json(folder/'article.json'))
    validation = dict(preparation.validation)
    validation['text_integrity'] = review
    codes = set(reference_integrity.MESSAGES) | {'SOURCE_REFERENCE_WARNING_LIMIT'}
    validation['warnings'] = [w for w in validation.get('warnings', []) if w.get('code') not in codes] + review['warnings']
    preparation.validation = validation
    preparation.save(update_fields=['validation'])


def preparation_dir(preparation):
    return settings.DATA_DIR/'staging'/str(preparation.owner_id)/str(preparation.id)


def expire_preparations():
    for item in Preparation.objects.filter(expires_at__lt=timezone.now()).exclude(state__in=['expired', 'deleted']):
        folder = preparation_dir(item)
        if folder.exists():
            remove_private_directory(folder, settings.DATA_DIR/'staging')
        # Keep the durable receipt of already published work.
        if item.state != 'published':
            item.state = 'expired'
            item.save(update_fields=['state'])


def begin(owner, kind, metadata=None):
    expire_preparations()
    preparation = Preparation.objects.create(
        owner=owner, kind=kind, expires_at=timezone.now()+timedelta(days=30 if kind == 'task' else 7), metadata=metadata or {})
    folder = preparation_dir(preparation)
    folder.mkdir(parents=True, exist_ok=False)
    return preparation, folder


def save_upload(upload, path, limit, progress=None):
    total = 0
    if progress:progress.stage('保存上传文件',upload.size)
    with Path(path).open('xb') as output:
        for chunk in upload.chunks():
            total += len(chunk)
            if total > limit:
                raise PackageError('UPLOAD_LIMIT', '文件超过允许上传的大小。')
            output.write(chunk)
            if progress:progress.tick('保存上传文件',total,upload.size)
    if not total:
        raise PackageError('UPLOAD_EMPTY', '上传的文件为空。')


def mark_failed(preparation, error):
    preparation.state = 'failed'
    preparation.validation = repair_report(error)
    preparation.save(update_fields=['state', 'validation', 'metadata', 'source_sha256'])
    folder = preparation_dir(preparation)
    # Failed packages are unnecessary for the repair report. Discard only this
    # preparation's uploaded bytes; metadata and its structured report remain.
    if folder.exists():
        remove_private_directory(folder, settings.DATA_DIR/'staging')
    folder.mkdir(parents=True, exist_ok=True)


def prepare_task(owner, upload, progress=None, document_type='paper'):
    document_type = document_profiles.document_type(document_type)
    preparation, folder = begin(owner, 'task', {'original_filename': upload.name, 'document_type': document_type})
    if progress:progress.bind(preparation)
    try:
        extension = Path(upload.name).suffix.lower()
        if extension not in {'.pdf', '.docx'}:
            raise PackageError('TASK_TYPE', '请选择普通 PDF 或 DOCX；不支持 DOC、DOCM、RTF 或 ZIP 作为原论文。')
        path = folder/('input'+extension)
        save_upload(upload, path, MAX_SOURCE, progress)
        if progress:progress.done('原文已保存');progress.stage('隔离解析原文 · 处理中')
        try:
            inspected = inspect_media({'source': path}, settings.DATA_DIR/'parser-work')['items']['source']
        except SandboxError as error:
            raise PackageError('SOURCE_PARSE', str(error))
        if progress:progress.done('原文解析完成')
        task = build_task(path, upload.name, folder/'task.zip', preparation.id, progress=progress, document_type=document_type)
        preparation.source_sha256 = task['inputs'][0]['sha256']
        if progress:progress.stage('核对任务包哈希 · 处理中')
        preparation.package_sha256 = sha_file(folder/'task.zip')
        if progress:progress.done('任务包哈希已核对');progress.stage('保存任务记录 · 处理中')
        preparation.validation = {k: v for k, v in inspected.items() if k not in {'index', 'text'}}
        preparation.state = 'ready'
        preparation.save()
        if progress:progress.done('任务包已准备')
    except PackageError as error:
        mark_failed(preparation, error)
    except OSError:
        mark_failed(preparation, PackageError('STORAGE', '暂存文件写入失败，请检查可用磁盘空间。'))
    return preparation


def prepare_result(owner, upload, note='', retry=None, progress=None, expected_source_sha256='', expected_document_type=None, material_type=None):
    previous = None
    if retry:
        previous = Preparation.objects.filter(pk=retry, owner=owner, kind='result').first()
    metadata = dict(previous.metadata) if previous else {'note': note}
    material_type = material_type or metadata.get('material_type')
    if material_type:
        metadata['material_type'] = material_type
    if previous:
        metadata['note'] = note or previous.metadata.get('note','')
    preparation, folder = begin(owner, 'result', metadata)
    if progress:progress.bind(preparation)
    if previous:
        preparation.source_sha256 = previous.source_sha256
    try:
        if not upload.name.lower().endswith('.zip'):
            raise PackageError('PKG_TYPE', '请选择 AI 返回的 .gareader.zip 论文成品。')
        archive = folder/'result.zip'
        save_upload(upload, archive, MAX_PACKAGE, progress)
        if progress:progress.done('结果包已保存');progress.stage('核对结果包哈希 · 处理中')
        preparation.package_sha256 = sha_file(archive)
        if progress:progress.done('结果包哈希已核对')
        candidates = Preparation.objects.filter(owner=owner, kind='result', package_sha256=preparation.package_sha256,
            state__in=['ready','published'], expires_at__gt=timezone.now()).exclude(pk=preparation.pk)
        duplicate = next((p for p in candidates if not material_type or p.state == 'published' or
            material_type == p.metadata.get('material_type', MaterialType.for_package(p.metadata.get('document_type')))), None)
        if duplicate:
            if expected_source_sha256 and duplicate.source_sha256 != expected_source_sha256:
                raise PackageError('BATCH_SOURCE','批次清单与结果包主原文不匹配，未导入。')
            if expected_document_type and duplicate.metadata.get('document_type', 'paper') != expected_document_type:
                raise PackageError('BATCH_DOCUMENT_TYPE', '结果包类型与原任务不同，未导入。')
            refresh_reference_review(duplicate)
            if progress:progress.bind(duplicate)
            remove_private_directory(folder, settings.DATA_DIR/'staging')
            preparation.delete()
            return duplicate
        names = unpack_result(archive, folder/'content', progress=progress)
        if progress:progress.done('压缩包已完整展开')
        checked = validate_result(folder/'content', names, settings.DATA_DIR/'parser-work', progress=progress)
        if expected_source_sha256 and checked['source_sha256'] != expected_source_sha256:
            raise PackageError('BATCH_SOURCE','批次清单与结果包主原文不匹配，未导入。')
        article = checked['article']
        if expected_document_type and article.get('document_type', 'paper') != expected_document_type:
            raise PackageError('BATCH_DOCUMENT_TYPE', '结果包类型与原任务不同，未导入。')
        if len(article['source_language']) > 40 or any(len(value or '') > 1000 for value in article['title'].values()):
            raise PackageError('METADATA_LENGTH', '题名或语言代码超过网站允许长度。', path='article.json')
        if previous and previous.source_sha256 and previous.source_sha256 != checked['source_sha256']:
            raise PackageError('REPAIR_SOURCE', '修复包的主原文件与上次不同，未复用旧任务信息。请作为新上传处理。')
        preparation.source_sha256 = checked['source_sha256']
        from .vocabulary import imported_tags
        tag_import = {}
        try:
            ai_tags = imported_tags(article, diagnostics=tag_import)
        except ValueError as error:
            raise PackageError('TAGS', str(error), path='article.json/tags')
        defaults = {
            'title_en': article['title']['source'] if article['mode'] == 'translated' else '',
            'title_zh': article['title']['zh'] or article['title']['source'],
            'authors': '、'.join(article['authors'])[:1000], 'year': article['year'],
            'note': note, 'source_url': '', 'categories': [], 'tags': [t.pk for t in ai_tags],
            'document_key': article['document_key'], 'content_mode': article['mode'],
            'document_type': article.get('document_type', 'paper'),
            'material_type': material_type or MaterialType.for_package(article.get('document_type')),
            'source_language': article['source_language'], 'is_demo': article['is_demo'],
        }
        if previous and previous.source_sha256 == preparation.source_sha256:
            for key in ['title_en', 'title_zh', 'authors', 'year', 'note', 'source_url', 'categories', 'tags']:
                if key in previous.metadata:
                    defaults[key] = previous.metadata[key]
        preparation.metadata = defaults
        if progress:progress.stage('生成正文预览 · 处理中')
        revision_id=preparation.id
        if (settings.DATA_DIR/'replica.json').is_file():
            revision_id=uuid.uuid5(uuid.NAMESPACE_URL,'gareader:revision:'+checked['source_sha256']+':'+checked['content_identity'])
        manifest = build_snapshot(folder/'content', checked, revision_id)
        if progress:progress.done('正文预览已生成');progress.stage('保存检查记录 · 处理中')
        preparation.validation = {
            'content_identity': checked['content_identity'], 'warnings': checked['warnings'],
            'text_integrity': checked['text_integrity'],
            'counts': {kind: sum(unit['kind'] == kind for unit in article['units'])
                       for kind in {unit['kind'] for unit in article['units']}},
            'manifest_sha256': sha_file(folder/'content/representation-manifest.json'),
            'assets': manifest['assets'], 'pdf_label': manifest['pdf_label'],
            'suggested_tags': article['suggested_tags'], 'scope': article['scope'],
            'tag_import': tag_import,
            'production_record': checked['report']['production'],
        }
        preparation.state = 'ready'
        preparation.save()
        if progress:progress.done('结果检查完成')
    except PackageError as error:
        mark_failed(preparation, error)
    except OSError:
        mark_failed(preparation, PackageError('STORAGE', '暂存文件写入失败，请检查可用磁盘空间。'))
    return preparation


def verify_snapshot(preparation, folder=None):
    folder = folder or preparation_dir(preparation)/'content'
    if not folder.is_dir():
        raise PackageError('STAGE_EXPIRED', '暂存文件已失效，请重新上传。')
    expected = preparation.validation['assets']
    entries = list(folder.rglob('*'))
    if folder.is_symlink() or folder.is_junction() or any(p.is_symlink() or p.is_junction() for p in entries):
        raise PackageError('STAGE_CHANGED','预览后的文件出现链接或目录跳转，未发布。')
    actual = {p.relative_to(folder).as_posix() for p in entries if p.is_file()}
    if actual != set(expected)|{'representation-manifest.json'}:
        raise PackageError('STAGE_CHANGED', '预览后的暂存文件已改变，未发布。')
    for name, digest in expected.items():
        path = folder/name
        if not path.is_file() or path.is_symlink() or sha_file(path) != digest:
            raise PackageError('STAGE_CHANGED', '预览后的暂存内容校验失败，未发布。', path=name)
    if sha_file(folder/'representation-manifest.json') != preparation.validation['manifest_sha256']:
        raise PackageError('STAGE_CHANGED', '内容定位清单已改变，未发布。')
    return folder


def publish_result(preparation_id, owner, submitted):
    destination, new_root = None, None
    created_destination = False
    created_root = False
    try:
        with transaction.atomic():
            preparation = Preparation.objects.select_for_update().get(pk=preparation_id, owner=owner, kind='result')
            if preparation.state == 'published':
                return preparation.paper
            if preparation.state != 'ready' or preparation.expires_at < timezone.now():
                raise PackageError('STAGE_STATE', '该成品暂不可发布，请重新检查或上传。')
            form = StandardMetadataForm(submitted, initial={'material_type': preparation.metadata.get('material_type') or MaterialType.for_package(preparation.metadata.get('document_type'))}, mode=preparation.metadata['content_mode'],
                                        document_type=preparation.metadata.get('document_type'), user=owner)
            if not form.is_valid():
                raise PackageError('METADATA', '分类、标签或论文信息已失效，请核对表单。')
            values = form.cleaned_data
            source = verify_snapshot(preparation)
            metadata = {key: values[key] for key in ['title_en', 'title_zh', 'authors', 'year', 'note', 'source_url']}
            target = values.get('revision_target')
            matching = Paper.objects.filter(source_sha256=preparation.source_sha256)
            if target:
                paper = Paper.objects.select_for_update().filter(pk=target).first()
                if not paper or not (owner.is_staff or paper.submitter_id == owner.id) or paper.source_sha256 != preparation.source_sha256:
                    raise PackageError('REVISION_PERMISSION', '该论文不属于可更新的同源内容，未替换。')
                if paper.document_key and paper.document_key != preparation.metadata['document_key']:
                    raise PackageError('REVISION_ID', '同一论文的新修订必须保留 document_key。')
            else:
                if matching.exists():
                    raise PackageError('SOURCE_EXISTS', '此原论文已有入库记录。请明确选择有权修改的论文作为新内容修订。')
                if Paper.objects.filter(raw_hash=preparation.package_sha256).exists():
                    raise PackageError('RESULT_EXISTS', '此成品已在论文库中，未重复发布。')
                paper = Paper(id=uuid.uuid5(uuid.NAMESPACE_URL,'gareader:standard:'+preparation.source_sha256) if (settings.DATA_DIR/'replica.json').is_file() else uuid.uuid4(), submitter=owner, material_type=values['material_type'],
                              raw_hash=preparation.package_sha256, profile='gareader.article-1.0',
                              content_hash='', validation={}, **metadata)
                new_root = settings.DATA_DIR/'papers'/str(paper.id)
            identity = preparation.validation['content_identity']
            old = PaperRevision.objects.filter(paper=paper, identity=identity).first() if paper.pk and not new_root else None
            if old:
                if old.pk != paper.current_revision_id:
                    raise PackageError('RESULT_EXISTS', '此成品与已保存的旧修订相同，请从论文历史版本打开；当前正文未替换。')
                for key, value in metadata.items():
                    setattr(paper, key, value)
                paper.save(update_fields=list(metadata))
                from .category_policy import import_categories
                import_categories(paper,values['categories'],owner,is_new=False)
                from .vocabulary import merge_import_tags
                merge_import_tags(paper, values['tags'])
                preparation.paper, preparation.revision, preparation.state = paper, old, 'published'
                preparation.save(update_fields=['paper', 'revision', 'state'])
                return paper
            manifest = json.loads((source/'representation-manifest.json').read_text(encoding='utf-8'))
            for key, value in metadata.items():
                setattr(paper, key, value)
            paper.content_format = 'gareader.article-1.0'
            for key in ['source_language', 'content_mode', 'document_key', 'is_demo']:
                setattr(paper, key, preparation.metadata[key])
            paper.source_sha256 = preparation.source_sha256
            paper.content_hash = manifest['content_hash']
            paper.has_pdf = bool(manifest['pdf_sha256'])
            paper.has_map = False
            paper.validation = json.loads((source/'validation.json').read_text(encoding='utf-8'))
            paper.save()
            from .category_policy import import_categories
            import_categories(paper,values['categories'],owner,is_new=bool(new_root))
            from .vocabulary import merge_import_tags
            merge_import_tags(paper, values['tags'])
            revision_id=uuid.UUID(manifest['revision_id'])
            destination = settings.DATA_DIR/'papers'/str(paper.id)/'revisions'/str(revision_id)
            if destination.exists() or (new_root and new_root.exists()):
                raise PackageError('STORAGE_CONFLICT', '发布位置已有文件，未覆盖。请重新上传或联系管理员核对。')
            if new_root:
                new_root.mkdir(parents=True, exist_ok=False)
                created_root = True
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.mkdir(exist_ok=False)
            created_destination = True
            shutil.copytree(source, destination, dirs_exist_ok=True)
            verify_snapshot(preparation, destination)
            revision = PaperRevision.objects.create(
                id=revision_id, paper=paper, identity=identity, content_hash=paper.content_hash,
                pdf_sha256=manifest['pdf_sha256'], manifest_sha256=preparation.validation['manifest_sha256'],
                title_en=paper.title_en, title_zh=paper.title_zh, content_format=paper.content_format,
                source_language=paper.source_language, content_mode=paper.content_mode,
                source_sha256=paper.source_sha256, document_key=paper.document_key, is_demo=paper.is_demo)
            paper.current_revision = revision
            paper.save(update_fields=['current_revision'])
            preparation.paper, preparation.revision, preparation.state = paper, revision, 'published'
            preparation.metadata.update({
                **metadata, 'categories': [c.pk for c in values['categories']],
                'tags': [t.pk for t in values['tags']],
            })
            preparation.save()
        return paper
    except Exception:
        if created_destination and destination.exists():
            remove_private_directory(destination, settings.DATA_DIR/'papers')
        if created_root and new_root.exists():
            remove_private_directory(new_root, settings.DATA_DIR/'papers')
        raise
