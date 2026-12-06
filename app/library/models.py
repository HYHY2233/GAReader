import uuid
import unicodedata
from django.conf import settings
from django.db import models
from django.db.models import Q

class Category(models.Model):
    name = models.CharField('分类', max_length=60, unique=True)
    sort_order = models.IntegerField('排列顺序', default=0)
    description = models.TextField('说明', max_length=2000, blank=True, default='', db_default='')
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='created_categories')
    created_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1, db_default=1)
    class Meta:
        verbose_name = '分类'
        verbose_name_plural = '分类'
        ordering = ['sort_order', 'id']
    def __str__(self): return self.name

def tag_name(value):
    return ' '.join(unicodedata.normalize('NFKC', value).split())

class Tag(models.Model):
    name = models.CharField('标签', max_length=60)
    normalized_name = models.CharField(max_length=180, unique=True, editable=False)
    active = models.BooleanField('可用于新上传', default=True)
    sort_order = models.IntegerField('排列顺序', default=0)
    class Meta:
        verbose_name = '标签'
        verbose_name_plural = '标签'
        ordering = ['sort_order', 'name', 'id']
    def clean(self):
        from django.core.exceptions import ValidationError
        self.name = tag_name(self.name)
        self.normalized_name = self.name.casefold()
        if not self.name: raise ValidationError({'name': '标签不能为空。'})
        if Tag.objects.exclude(pk=self.pk).filter(normalized_name=self.normalized_name).exists():
            raise ValidationError({'name': '规范化后已有同名标签，请使用或合并原标签。'})
    def save(self, *args, **kwargs):
        self.name = tag_name(self.name)
        self.normalized_name = self.name.casefold()
        super().save(*args, **kwargs)
    def __str__(self): return self.name

class CandidateTagBinding(models.Model):
    """Candidate identity survives display-name edits and explicit admin merges."""
    vocabulary = models.CharField(max_length=64, default='gareader.tag-vocabulary')
    candidate_id = models.CharField(max_length=96)
    tag = models.ForeignKey(Tag, on_delete=models.PROTECT, related_name='candidate_bindings')
    first_version = models.CharField(max_length=32)
    last_version = models.CharField(max_length=32)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['vocabulary','candidate_id'], name='stable_candidate_tag_binding')]

class MaterialType(models.TextChoices):
    PAPER = 'paper', '论文'
    SPECIFICATION = 'specification', '规范标准'
    SOFTWARE_MANUAL = 'software_manual', '软件说明手册'
    SCHEMATIC = 'schematic', '原理图'
    OTHER = 'other', '其它文章'

    @classmethod
    def for_package(cls, document_type):
        return cls(document_type) if document_type in (cls.SPECIFICATION, cls.SOFTWARE_MANUAL, cls.OTHER) else cls.PAPER


class Paper(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title_en = models.CharField('英文题名', max_length=1000)
    title_zh = models.CharField('中文题名', max_length=1000)
    authors = models.CharField('作者', max_length=1000, blank=True)
    year = models.PositiveSmallIntegerField('年份', null=True, blank=True)
    note = models.CharField('分享说明', max_length=500, blank=True)
    source_url = models.URLField('来源链接', max_length=2000, blank=True)
    material_type = models.CharField('资料大类', max_length=20, choices=MaterialType.choices,
                                     default=MaterialType.PAPER, db_index=True)
    categories = models.ManyToManyField(Category, verbose_name='分类', blank=True)
    category_version = models.PositiveIntegerField(default=1, db_default=1)
    tags = models.ManyToManyField(Tag, verbose_name='标签', blank=True)
    submitter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    visible = models.BooleanField('公开给成员', default=True)
    raw_hash = models.CharField(max_length=64, unique=True)
    content_hash = models.CharField(max_length=64)
    profile = models.CharField(max_length=40)
    has_pdf = models.BooleanField(default=False)
    has_map = models.BooleanField(default=False)
    trusted_original = models.BooleanField(default=False)
    validation = models.JSONField(default=dict)
    current_revision = models.ForeignKey('PaperRevision', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    content_format = models.CharField(max_length=24, default='legacy-html')
    source_language = models.CharField(max_length=40, default='en')
    content_mode = models.CharField(max_length=16, default='translated')
    source_sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    document_key = models.CharField(max_length=96, blank=True)
    is_demo = models.BooleanField(default=False)
    class Meta:
        verbose_name = '论文'
        verbose_name_plural = '论文'
        constraints = [models.CheckConstraint(condition=Q(material_type__in=MaterialType.values),
                                             name='paper_valid_material_type')]
    def __str__(self): return self.title_zh

class Rating(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='ratings')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    dimension = models.CharField(max_length=12, choices=[('interesting', '有意思'), ('importance', '重要性')])
    value = models.IntegerField()
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['paper', 'user', 'dimension'], name='rating_one_per_dimension'),
                       models.CheckConstraint(condition=Q(dimension__in=['interesting', 'importance']), name='rating_valid_dimension'),
                       models.CheckConstraint(condition=Q(value__in=[1,2,3,4,5]), name='rating_valid_value')]

class Comment(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='replies')
    reply_to = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='targeted_replies')
    body = models.TextField('评论')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    edited = models.BooleanField(default=False)
    deleted = models.BooleanField(default=False)
    hidden = models.BooleanField('已隐藏', default=False)
    request_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    version = models.PositiveIntegerField(default=1)
    reaction_version = models.PositiveIntegerField(default=0)
    def save(self,*args,**kwargs):
        if self._state.adding and self.request_key and (settings.DATA_DIR/'replica.json').is_file():
            from .replica import named_id
            self.pk=named_id("comment",self.user_id,str(self.request_key))
        return super().save(*args,**kwargs)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'request_key'], name='comment_idempotency_key')]
        verbose_name = '评论'
        verbose_name_plural = '评论'


class PaperRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='revisions')
    identity = models.CharField(max_length=64)
    content_hash = models.CharField(max_length=64)
    pdf_sha256 = models.CharField(max_length=64, blank=True)
    manifest_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    title_en = models.CharField(max_length=1000)
    title_zh = models.CharField(max_length=1000)
    content_format = models.CharField(max_length=24, default='legacy-html')
    source_language = models.CharField(max_length=40, default='en')
    content_mode = models.CharField(max_length=16, default='translated')
    source_sha256 = models.CharField(max_length=64, blank=True)
    document_key = models.CharField(max_length=96, blank=True)
    is_demo = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['paper', 'identity'], name='paper_revision_identity')]
        ordering = ['created_at', 'id']


class AnnotationAnchor(models.Model):
    comment = models.OneToOneField(Comment, on_delete=models.CASCADE, primary_key=True, related_name='annotation')
    revision = models.ForeignKey(PaperRevision, on_delete=models.PROTECT, related_name='anchors')
    source = models.JSONField()
    schema_version = models.PositiveSmallIntegerField(default=1)


class Preparation(models.Model):
    """Owner-bound, expiring task/result staging and durable publish receipt."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=[('task', '制作任务'), ('result', '论文成品')])
    state = models.CharField(max_length=12, default='processing', choices=[
        ('processing', '处理中'), ('ready', '可用'), ('failed', '检查失败'),
        ('published', '已发布'), ('expired', '已过期'), ('deleted', '已删除')])
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    metadata = models.JSONField(default=dict)
    validation = models.JSONField(default=dict)
    package_sha256 = models.CharField(max_length=64, blank=True)
    source_sha256 = models.CharField(max_length=64, blank=True)
    paper = models.ForeignKey(Paper, null=True, blank=True, on_delete=models.PROTECT)
    revision = models.ForeignKey(PaperRevision, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=Q(kind__in=['task', 'result']), name='preparation_valid_kind')]


class CommentReaction(models.Model):
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name='reactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    emoji = models.CharField(max_length=16)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['comment', 'user'], name='one_reaction_per_reader')]


class PaperReaction(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='reactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    emoji = models.CharField(max_length=16)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['paper', 'user'], name='one_paper_reaction_per_reader')]


class PaperTagDecision(models.Model):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='tag_decisions')
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    removed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['paper', 'tag'], name='paper_manual_tag_decision')]


class BatchJob(models.Model):
    """Small, owner-bound work receipt; immutable uploads stay outside public media."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    client_key = models.UUIDField()
    kind = models.CharField(max_length=8, choices=Preparation._meta.get_field('kind').choices)
    state = models.CharField(max_length=16, default='uploading')
    specs = models.JSONField(default=list)
    received_bytes = models.PositiveBigIntegerField(default=0)
    cancel_requested = models.BooleanField(default=False)
    run_token = models.CharField(max_length=40, blank=True)
    message = models.CharField(max_length=1000, blank=True)
    retry_preparation = models.UUIDField(null=True, blank=True)
    archive_sha256 = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField(db_index=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['owner','client_key'],name='batch_owner_request_key'),
                       models.CheckConstraint(condition=Q(kind__in=['task','result']),name='batch_valid_kind')]


class BatchItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(BatchJob, on_delete=models.CASCADE, related_name='items')
    ordinal = models.PositiveSmallIntegerField()
    original_filename = models.CharField(max_length=240)
    input_name = models.CharField(max_length=96, blank=True)
    input_sha256 = models.CharField(max_length=64, blank=True)
    expected_source_sha256 = models.CharField(max_length=64, blank=True)
    source_item = models.UUIDField(null=True, blank=True)
    preparation = models.ForeignKey(Preparation, null=True, blank=True, on_delete=models.PROTECT, related_name='batch_items')
    state = models.CharField(max_length=16, default='pending')
    percent = models.PositiveSmallIntegerField(default=0)
    checks_done = models.PositiveSmallIntegerField(default=0)
    checks_total = models.PositiveSmallIntegerField(default=0)
    stage = models.CharField(max_length=160, blank=True)
    stage_done = models.PositiveBigIntegerField(default=0)
    stage_total = models.PositiveBigIntegerField(null=True, blank=True)
    error = models.CharField(max_length=1000, blank=True)
    publish_error = models.CharField(max_length=1000, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['ordinal','id']
        constraints = [models.UniqueConstraint(fields=['job','ordinal'],name='batch_item_ordinal')]


class CategoryEvent(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='events')
    paper = models.ForeignKey(Paper, null=True, on_delete=models.SET_NULL)
    paper_id_snapshot = models.UUIDField(null=True)
    paper_title = models.CharField(max_length=1000)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    actor_label = models.CharField(max_length=350)
    action = models.CharField(max_length=8, choices=[('added','加入'),('removed','移除'),('updated','修改分类')])
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['category','id'], name='category_event_order')]
