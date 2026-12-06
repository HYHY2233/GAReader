import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.validators import FileExtensionValidator
from django.db import DatabaseError, IntegrityError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .article import FormatError, digest
from .media_sandbox import SandboxError, inspect_media
from .models import MaterialType, Paper
from .storage import publish, write_bundle


class SchematicForm(forms.Form):
    source = forms.FileField(
        label='图纸文件',
        validators=[FileExtensionValidator(['pdf', 'png', 'jpg', 'jpeg', 'html', 'htm'],
                                          message='请选择 HTML、PDF、PNG 或 JPG 图纸。')],
        widget=forms.FileInput(attrs={'accept': '.html,.htm,.pdf,.png,.jpg,.jpeg'}),
    )
    title = forms.CharField(label='图名（选填）', required=False, max_length=1000,
                            widget=forms.TextInput(attrs={'placeholder': '默认使用文件名'}))


def existing_schematic(raw_hash, user):
    paper = Paper.objects.filter(raw_hash=raw_hash).first()
    if paper and not (paper.visible or user.is_staff):
        raise forms.ValidationError('此图纸已有入库记录。')
    return paper


def validate_drawing_html(source):
    markup = re.compile(r'<(?:!doctype\s+html|[a-z][a-z0-9:-]*)[\s/>]', re.IGNORECASE)
    has_markup = False
    tail = ''
    try:
        with source.open(encoding='utf-8-sig') as stream:
            for chunk in iter(lambda: stream.read(65536), ''):
                if '\x00' in chunk:
                    raise forms.ValidationError('请选择 UTF-8 编码的 HTML 文件。')
                if not has_markup:
                    has_markup = bool(markup.search(tail + chunk))
                    tail = chunk[-128:]
    except UnicodeDecodeError as exc:
        raise forms.ValidationError('请将 HTML 图纸保存为 UTF-8 编码后再上传。') from exc
    if not has_markup:
        raise forms.ValidationError('文件中未找到 HTML 标记，请检查图纸内容。')


def publish_schematic(upload, title, user):
    suffix = Path(upload.name).suffix.lower()
    filename = {'.html': 'drawing.html', '.htm': 'drawing.html', '.pdf': 'original.pdf',
                '.png': 'image-0.png', '.jpg': 'image-0.jpeg', '.jpeg': 'image-0.jpeg'}[suffix]
    staging = settings.DATA_DIR / 'staging'
    staging.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=staging) as temporary:
        source = Path(temporary) / filename
        checksum = hashlib.sha256()
        with source.open('wb') as stream:
            for chunk in upload.chunks():
                stream.write(chunk)
                checksum.update(chunk)
        body = '<main></main>' if filename in {'original.pdf', 'drawing.html'} else (
            '<main><figure id="drawing" class="shared-figure">'
            '<img src="@@IMAGE:0@@" alt="原理图"></figure></main>'
        )
        # Bind the existing snapshot format to the original bytes, independent of the display name.
        raw = (f'<!-- schematic {filename} {checksum.hexdigest()} -->' + body).encode('utf-8')
        raw_hash = digest(raw)
        existing = existing_schematic(raw_hash, user)
        if existing:
            return existing
        pdf_index = None
        if filename == 'drawing.html':
            validate_drawing_html(source)
        else:
            media = inspect_media({'drawing': source}, settings.DATA_DIR / 'parser-work')['items']['drawing']
            pdf_index = media.get('index')
        article = {
            'body': body, 'nav': {'sections': [], 'figures': [], 'tables': [], 'equations': []},
            'images': [], 'raw_hash': raw_hash, 'content_hash': digest(body.encode('utf-8')),
            'profile': 'schematic-original', 'validation': {},
        }
        bundle = Path(temporary) / 'bundle'
        write_bundle(bundle, article, raw)
        source.rename(bundle / filename)
        metadata = {'title_zh': title or Path(upload.name).stem, 'title_en': '',
                    'material_type': MaterialType.SCHEMATIC, 'content_format': 'schematic-original',
                    'content_mode': 'original', 'source_language': 'und', 'source_sha256': checksum.hexdigest()}
        try:
            return publish(bundle, article, metadata, [], user, pdf_index=pdf_index)
        except (FormatError, IntegrityError) as exc:
            if isinstance(exc, FormatError) and exc.code != 'FMT_DUPLICATE':
                raise
            existing = existing_schematic(raw_hash, user)
            if existing:
                return existing
            raise


@login_required
@require_http_methods(['GET', 'POST'])
def upload_schematic(request):
    form = SchematicForm(request.POST, request.FILES) if request.method == 'POST' else SchematicForm()
    if form.is_bound:
        if getattr(request, 'upload_limit_error', False):
            form.add_error('source', '图纸文件不能超过 150 MiB。')
        elif set(request.FILES) - {'source'} or len(request.FILES.getlist('source')) > 1:
            form.add_error('source', '请每次选择一份图纸。')
        if form.is_valid():
            try:
                paper = publish_schematic(form.cleaned_data['source'], form.cleaned_data['title'], request.user)
                return redirect('reader', pk=paper.pk)
            except (forms.ValidationError, SandboxError, FormatError) as exc:
                form.add_error('source', exc if isinstance(exc, forms.ValidationError) else str(exc))
            except (OSError, DatabaseError):
                form.add_error(None, '图纸暂时无法保存，请重试。')
    return render(request, 'library/upload_schematic.html', {'form': form}, status=400 if form.errors else 200)
