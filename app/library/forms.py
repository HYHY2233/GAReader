from django import forms
import json
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from urllib.parse import urlsplit
from .models import Category, MaterialType, Tag
from .production_kit.tools import document_profiles


class LoginForm(AuthenticationForm):
    error_messages = {'invalid_login': '登录名或密码不正确。', 'inactive': '此账户已停用。'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].label = '登录名'
        self.fields['username'].widget.attrs['autocomplete'] = 'username'


class RegistrationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'first_name')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].label = '登录名'
        self.fields['username'].help_text = '可用中文、字母、数字及 @ . + - _。'
        self.fields['username'].widget.attrs['autocomplete'] = 'username'
        self.fields['first_name'].label = '昵称（选填）'
        self.fields['first_name'].widget.attrs['autocomplete'] = 'nickname'
        self.fields['password1'].label = '密码'
        self.fields['password1'].help_text = '至少 10 位，请避免纯数字或常见密码。'
        self.fields['password2'].label = '确认密码'
        self.fields['password2'].help_text = ''

    def clean_username(self):
        username = super().clean_username()
        if username and username.casefold().startswith('guest_'):
            raise forms.ValidationError('此登录名前缀已保留，请换一个登录名。')
        return username


class CategoryEditForm(forms.Form):
    name=forms.CharField(label='分类名称',max_length=60)
    description=forms.CharField(label='说明（选填）',max_length=2000,required=False,widget=forms.Textarea(attrs={'rows':3}))
    version=forms.IntegerField(widget=forms.HiddenInput,min_value=1)

class CategoryCheckboxes(forms.CheckboxSelectMultiple):
    def value_from_datadict(self,data,files,name):
        if name+'_json' in data:
            try:
                values=json.loads(data[name+'_json'])
                if not isinstance(values,list) or any(type(v) is not int or v<=0 for v in values):raise ValueError()
                return values
            except (ValueError,TypeError):return ['invalid-category-selection']
        return super().value_from_datadict(data,files,name)

class MetadataForm(forms.Form):
    categories = forms.ModelMultipleChoiceField(label='主题分类（可多选，可不选）', required=False, queryset=Category.objects.all(), widget=CategoryCheckboxes)
    tags = forms.ModelMultipleChoiceField(label='标签（1—5 项）', queryset=Tag.objects.filter(active=True),
        widget=forms.SelectMultiple(attrs={'size': 6, 'data-tag-select': ''}),
        error_messages={'required': '请至少选择1个标签。', 'invalid_choice': '标签不存在或已停用，请重新选择。'})
    title_en = forms.CharField(label='英文题名（留空则提取）',max_length=1000,required=False)
    title_zh = forms.CharField(label='中文题名（留空则提取）',max_length=1000,required=False)
    note = forms.CharField(label='一句分享说明',max_length=500,required=False)
    authors = forms.CharField(label='作者',max_length=1000,required=False)
    year = forms.IntegerField(label='年份',min_value=1500,max_value=2200,required=False)
    source_url = forms.URLField(label='来源链接',required=False,max_length=2000)
    def __init__(self, *args, user=None, **kwargs):
        self.category_user = user
        super().__init__(*args, **kwargs)
    def clean_categories(self):
        values = self.cleaned_data['categories']
        from .category_policy import registered_reader, can_select_initial_categories
        editing = hasattr(self, 'original_category_ids')
        allowed = registered_reader(self.category_user) if editing else can_select_initial_categories(self.category_user)
        if self.category_user is not None and not allowed:
            raw = self.fields['categories'].widget.value_from_datadict(self.data,self.files,'categories')
            original = {str(v.pk if hasattr(v,'pk') else v) for v in self.initial.get('categories',[])}
            if raw and set(map(str,raw)) != original: raise forms.ValidationError('匿名身份不能修改文章分类，请使用正式账号。')
        selected=set(values.values_list('pk',flat=True))
        original=getattr(self,'original_category_ids',None)
        self.category_changed=original is None or selected!=original

        return values
    def clean_tags(self):
        values = self.cleaned_data['tags']
        if values.count() > 5: raise forms.ValidationError('最多选择5个标签。')
        return values
    def clean_source_url(self):
        value=self.cleaned_data['source_url']
        if value and urlsplit(value).scheme not in {'http','https'}:raise forms.ValidationError('来源链接仅支持 http 或 https。')
        return value

class PaperMetadataEditForm(MetadataForm):
    material_type = forms.ChoiceField(label='资料大类', choices=MaterialType.choices)
    category_version = forms.IntegerField(required=False, widget=forms.HiddenInput)
    remove_inactive_tags = forms.ModelMultipleChoiceField(label='勾选要移除的历史停用标签',
        queryset=Tag.objects.none(), required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, paper, **kwargs):
        self.original_category_ids=set(paper.categories.values_list('pk',flat=True))
        self.has_legacy_categories=False
        super().__init__(*args, **kwargs)
        self.initial.setdefault('categories',list(self.original_category_ids))
        self.initial.setdefault('category_version',paper.category_version)
        self.initial['material_type'] = paper.material_type
        if self.is_bound and 'material_type' not in self.data:
            self.fields['material_type'].disabled = True
        self.fields['categories'].required = False
        self.fields['categories'].label = '主题分类（可多选；仅注册账号可修改）'
        if self.is_bound and 'categories' not in self.data and 'categories_json' not in self.data and self.data.get('categories_present')!='1':
            self.fields['categories'].disabled=True
        from .category_policy import registered_reader
        if self.category_user is not None and not registered_reader(self.category_user): self.fields['categories'].disabled = True
        if paper.content_format == 'gareader.article-1.0':
            self.fields['title_en'].label = '原文题名'
            self.fields['title_zh'].required = True
            if paper.content_mode == 'zh_original':
                self.fields['title_en'].widget = forms.HiddenInput()
                self.fields['title_en'].disabled = True
                self.fields['title_zh'].label = '论文题名'
        elif paper.content_format == 'schematic-original':
            self.fields['title_zh'].label = '图名'
            self.fields['title_zh'].required = True
            self.fields['title_en'].disabled = True
            self.fields['title_en'].widget = forms.HiddenInput()
        self.inactive_tags = paper.tags.filter(active=False)
        self.fields['remove_inactive_tags'].queryset = self.inactive_tags
        # Existing inactive associations may be retained when only the title or note changes.
        self.fields['tags'].required = False
        self.fields['tags'].widget.attrs['data-tag-optional']='true'
        self.fields['tags'].label='标签（0—5 项，可稍后添加）'

    def clean(self):
        values = super().clean()
        removed = values.get('remove_inactive_tags', Tag.objects.none())
        retained = list(self.inactive_tags.exclude(pk__in=removed))
        values['retained_inactive_tags'] = retained
        if 'tags' not in self.errors:
            count = len(values.get('tags', [])) + len(retained)
            if count > 5: self.add_error('tags', '新增与保留的历史标签合计最多5个，请明确选择要移除的旧标签。')
        return values


class UploadForm(MetadataForm):
    html = forms.FileField(label='标准双语 HTML', widget=forms.FileInput(attrs={'accept':'.html'}))
    pdf = forms.FileField(label='原文 PDF（可选）',required=False,widget=forms.FileInput(attrs={'accept':'.pdf'}))
    mapping = forms.FileField(label='段落映射 JSON（可选）',required=False,widget=forms.FileInput(attrs={'accept':'.json'}))


class BatchFileInput(forms.FileInput):
    allow_multiple_selected = True
    def value_from_datadict(self,data,files,name):
        values=super().value_from_datadict(data,files,name)
        # Existing single-file POST routes retain their validation and fallback.
        return (values[-1] if values else None) if isinstance(values,list) else values


class TaskPreparationForm(forms.Form):
    document_type = forms.ChoiceField(choices=list(document_profiles.LABELS.items()), widget=forms.HiddenInput, initial='paper', required=False)
    source = forms.FileField(label='原文 PDF 或 DOCX',
                             widget=BatchFileInput(attrs={'accept': '.pdf,.docx'}))


class ResultUploadForm(forms.Form):
    material_type = forms.ChoiceField(choices=list(document_profiles.LABELS.items()), widget=forms.HiddenInput, required=False)
    result = forms.FileField(label='AI 处理后的资料成品',
                             widget=BatchFileInput(attrs={'accept': '.gareader.zip,.zip'}))
    note = forms.CharField(label='分享说明（可选）', max_length=500, required=False,
                           widget=forms.TextInput(attrs={'id': 'id_result_note'}))
    retry = forms.UUIDField(required=False, widget=forms.HiddenInput)


class StandardMetadataForm(MetadataForm):
    material_type = forms.ChoiceField(label='资料大类', choices=MaterialType.choices)
    year = forms.IntegerField(label='年份', min_value=1500, max_value=2300, required=False)
    revision_target = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, mode='translated', document_type=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault('material_type', MaterialType.for_package(document_type))
        if self.is_bound and 'material_type' not in self.data:
            self.fields['material_type'].disabled = True
        self.fields['categories'].required = False
        self.fields['tags'].required = False
        self.fields['tags'].widget.attrs['data-tag-optional'] = 'true'
        self.fields['tags'].label = '标签（0—5 项，可稍后添加）'
        self.fields['title_en'].label = '原文题名'
        self.fields['title_zh'].label = '中文题名'
        if mode == 'zh_original':
            self.fields['title_en'].widget = forms.HiddenInput()
            self.fields['title_en'].disabled = True
            self.fields['title_en'].initial = ''
            self.fields['title_zh'].label = '论文题名'
        self.fields['title_zh'].required = True
        self.fields['title_en'].required = mode == 'translated'
