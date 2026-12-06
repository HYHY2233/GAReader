"""Versioned producer candidates; aliases share a single website tag."""
import json
from pathlib import Path
import unicodedata
from django.db import transaction
from .models import Tag, CandidateTagBinding, tag_name

def catalog():
    return json.loads((Path(__file__).parent/'production_kit/rules/tag-vocabulary.json').read_text(encoding='utf-8'))

def clean_tag(value):
    if not isinstance(value, str): raise ValueError('标签须为文字。')
    if any(unicodedata.category(c).startswith('C') for c in value): raise ValueError('标签含控制字符。')
    value = tag_name(value)
    if not 1 <= len(value) <= 60 or any(c in '<>&' or unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('标签须为 1—60 字，不含标记或控制字符。')
    return value

def candidate(value):
    value = clean_tag(value).casefold()
    return next((t for t in catalog()['tags'] if value in [x.casefold() for x in [t['id'], t['name'], *t['aliases']]]), None)

def lookup_tag(value):
    """Read-only lookup, safe to use before capacity/permission validation."""
    name = clean_tag(value); item = candidate(name)
    if item:
        binding = CandidateTagBinding.objects.filter(vocabulary=catalog()['format'],candidate_id=item['id']).select_related('tag').first()
        if binding: return binding.tag
    aliases = [item['name'], *item['aliases']] if item else [name]
    return Tag.objects.filter(normalized_name__in=[tag_name(a).casefold() for a in aliases]).order_by('id').first()

@transaction.atomic
def resolve_tag(value):
    name = clean_tag(value); item = candidate(name)
    tag = lookup_tag(value)
    if tag is None:
        name = item['name'] if item else name
        tag = Tag.objects.get_or_create(normalized_name=name.casefold(),defaults={'name':name})[0]
    if item:
        data = catalog()
        binding, _ = CandidateTagBinding.objects.get_or_create(vocabulary=data['format'],candidate_id=item['id'],
            defaults={'tag':tag,'first_version':data['version'],'last_version':data['version']})
        if binding.last_version != data['version']:
            binding.last_version=data['version'];binding.save(update_fields=['last_version'])
        return binding.tag
    return tag

def _legacy_imported_tags(values, diagnostics):
    # Suggestions are advice, not an explicit website selection. Preserve all
    # source strings; never create unsafe/unmatched terms or silently take five.
    if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
        raise ValueError('旧标签建议须为非空字符串数组。')
    data = catalog()
    aliases = {tag_name(name).casefold(): item for item in data['tags']
               for name in [item['id'], item['name'], *item['aliases']]}
    existing = {tag.normalized_name: tag for tag in Tag.objects.all()}
    bindings = {row.candidate_id: row.tag for row in CandidateTagBinding.objects
                .filter(vocabulary=data['format']).select_related('tag')}
    plans = {}
    for value in values:
        try: name = clean_tag(value).casefold()
        except ValueError: continue
        item = aliases.get(name)
        if item:
            tag = bindings.get(item['id'])
            if tag is None:
                matches = [existing[tag_name(alias).casefold()] for alias in [item['name'], *item['aliases']]
                           if tag_name(alias).casefold() in existing]
                tag = min(matches, key=lambda row: row.pk) if matches else None
            if tag is not None and not tag.active: continue
            key = ('tag', tag.pk) if tag else ('candidate', item['id'])
            plans.setdefault(key, ('candidate', item['id']))
        else:
            tag = existing.get(name)
            if tag and tag.active: plans.setdefault(('tag', tag.pk), ('existing', tag))
    over_limit = len(plans) > 5
    items = []
    if not over_limit:
        for kind, value in plans.values():
            tag = resolve_tag(value) if kind == 'candidate' else value
            if tag.active and tag not in items: items.append(tag)
    if diagnostics is not None:
        diagnostics.update(mode='legacy', original_count=len(values), matched_count=len(plans),
                           auto_selected_count=len(items), review_required=over_limit)
    return items

@transaction.atomic
def imported_tags(article, *, diagnostics=None):
    versioned = 'tags' in article
    if versioned and article.get('tag_vocabulary_version') != catalog()['version']:
        raise ValueError('不支持的标签候选表版本。')
    if not versioned and 'tag_vocabulary_version' in article:
        raise ValueError('标签候选表版本须与 tags 数组一起提供。')
    if not versioned:
        return _legacy_imported_tags(article.get('suggested_tags', []), diagnostics)
    chosen = article['tags']
    if not isinstance(chosen, list) or len(chosen) > 5:
        raise ValueError('标签须为最多 5 项的数组。')
    items = []
    for value in chosen:
        clean_tag(value)
        item = candidate(value)
        if versioned and (not item or item['id'] != value): raise ValueError('候选标签 ID 无效。')
        if item:
            tag = resolve_tag(item['id'])
            if tag.active and tag not in items: items.append(tag)
    if versioned and len(set(chosen)) != len(chosen): raise ValueError('候选标签 ID 不能重复。')
    if diagnostics is not None: diagnostics.update(mode='versioned', auto_selected_count=len(items))
    return items

def merge_import_tags(paper, values):
    blocked = paper.tag_decisions.filter(removed=True).values_list('tag_id', flat=True)
    # Existing/manual associations win, including deliberate removals and inactive tags.
    room = max(0, 5-paper.tags.count())
    paper.tags.add(*[t for t in values if t.pk not in blocked and not paper.tags.filter(pk=t.pk).exists()][:room])
