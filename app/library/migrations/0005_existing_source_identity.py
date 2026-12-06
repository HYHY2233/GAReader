from django.db import migrations


def record_source_identity(apps, schema_editor):
    Paper = apps.get_model('library', 'Paper')
    Revision = apps.get_model('library', 'PaperRevision')
    for revision in Revision.objects.filter(content_format='legacy-html').iterator():
        Revision.objects.filter(pk=revision.pk).update(source_sha256=revision.pdf_sha256)
    for paper in Paper.objects.filter(content_format='legacy-html').select_related('current_revision').iterator():
        if paper.current_revision:
            Paper.objects.filter(pk=paper.pk).update(source_sha256=paper.current_revision.pdf_sha256)


def guard_reverse(apps, schema_editor):
    Paper = apps.get_model('library', 'Paper')
    if Paper.objects.filter(content_format='gareader.article-1.0').exists():
        raise RuntimeError('已有 v5 标准论文，请使用升级前备份恢复到新目录并配合旧源码回退，不能就地删除格式信息。')


class Migration(migrations.Migration):
    dependencies = [('library', '0004_standard_packages')]
    operations = [migrations.RunPython(record_source_identity, guard_reverse)]
