"""Shared classification; article/account permissions remain separate."""
from django.db import transaction
from django.utils import timezone
from .identity import is_anonymous_reader
from .models import Category, CategoryEvent, Paper, tag_name
from .vocabulary import clean_tag
from .category_audit import category_actor
class CategoryConflict(ValueError): pass

def registered_reader(user):
    return bool(user and user.is_authenticated and user.is_active and not is_anonymous_reader(user)
                and user.has_usable_password() and not user.username.casefold().startswith('guest_'))

def can_select_initial_categories(user):
    return bool(user and user.is_authenticated and user.is_active and (registered_reader(user) or is_anonymous_reader(user)))

def can_change_categories(user,paper):
    return registered_reader(user) and (paper.visible or user.is_staff)

def category_values(values):
    values=[v.pk if isinstance(v,Category) else v for v in values]
    if any(type(v) is not int or v<=0 for v in values):raise ValueError('分类编号无效。')
    ids=set(values);rows=list(Category.objects.filter(pk__in=ids))
    if len(rows)!=len(ids):raise ValueError('所选分类已不存在，请重新选择。')
    return rows

@transaction.atomic
def assign_categories(paper,values,user,expected_version=None):
    locked=Paper.objects.select_for_update().get(pk=paper.pk)
    if not can_change_categories(user,locked):raise PermissionError('仅注册账号可修改论文分类。')
    if expected_version is not None and expected_version!=locked.category_version:raise CategoryConflict('分类已被其他人修改，请刷新后重新选择。')
    rows=category_values(values)
    with category_actor(user):locked.categories.set(rows)
    return rows

def description_value(value):
    if not isinstance(value,str) or len(value)>2000 or any(ord(c)<32 and c not in '\r\n\t' for c in value):raise ValueError('分类说明限 2000 字，不支持控制字符。')
    return value.strip()

@transaction.atomic
def create_category(name,user,description=''):
    if not registered_reader(user):raise PermissionError('只有注册账号可以创建分类。')
    name=clean_tag(name);description=description_value(description)
    # SQLite IMMEDIATE serializes all writers; preserve historical aliases.
    for item in Category.objects.all():
        if tag_name(item.name).casefold()==name.casefold():return item,False
    return Category.objects.create(name=name,description=description,creator=user,created_at=timezone.now()),True

@transaction.atomic
def update_category(category,name,description,user,expected_version):
    if not registered_reader(user):raise PermissionError('只有注册账号可以修改分类。')
    locked=Category.objects.select_for_update().get(pk=category.pk)
    if type(expected_version) is not int or expected_version!=locked.version:
        raise CategoryConflict('分类已被修改，请刷新页面核对最新内容后再保存。')
    name=clean_tag(name);description=description_value(description)
    if any(tag_name(c.name).casefold()==name.casefold() for c in Category.objects.exclude(pk=locked.pk)):
        raise ValueError('同名分类已存在，请使用不同的名称。')
    changes={field:{'before':getattr(locked,field),'after':value} for field,value in [('name',name),('description',description)] if getattr(locked,field)!=value}
    if changes:
        locked.name=name;locked.description=description;locked.version+=1
        locked.save(update_fields=['name','description','version'])
        CategoryEvent.objects.create(category=locked,action='updated',actor=user,
            actor_label=f'{user.first_name or user.username}（{user.username} · #{user.pk}）',changes=changes)
    return locked

@transaction.atomic
def change_membership(category,paper,user,add):
    locked=Paper.objects.select_for_update().get(pk=paper.pk)
    if not can_change_categories(user,locked):raise PermissionError('仅注册账号可修改论文分类。')
    with category_actor(user):
        if add:locked.categories.add(category)
        else:locked.categories.remove(category)

@transaction.atomic
def import_categories(paper,values,user,*,is_new):
    if not is_new:return list(paper.categories.all())
    rows=category_values(values);locked=Paper.objects.select_for_update().get(pk=paper.pk)
    if not can_select_initial_categories(user) or locked.submitter_id!=user.pk or locked.current_revision_id or locked.categories.exists():raise PermissionError('分类只能在首次发布时选择；发布后请使用注册账号修改。')
    with category_actor(user):locked.categories.set(rows)
    return rows
