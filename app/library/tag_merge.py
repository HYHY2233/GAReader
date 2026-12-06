"""Admin-only explicit merge preserves candidate identity and manual intent."""
from django.db import transaction
from .models import CandidateTagBinding, Paper, PaperTagDecision, Tag

@transaction.atomic
def merge_tags(source_ids, target_id):
    ids=set(source_ids)|{target_id}
    tags={t.pk:t for t in Tag.objects.select_for_update().filter(pk__in=ids)}
    if len(tags)!=len(ids) or target_id not in tags or not tags[target_id].active or len(ids)>20:
        raise ValueError('合并目标不存在、已停用或数量超限。')
    sources=ids-{target_id};target=tags[target_id]
    through=Paper.tags.through
    affected=set(through.objects.filter(tag_id__in=ids).values_list('paper_id',flat=True))
    affected.update(PaperTagDecision.objects.filter(tag_id__in=ids).values_list('paper_id',flat=True))
    for paper in Paper.objects.select_for_update().filter(pk__in=affected).order_by('pk'):
        decision=paper.tag_decisions.filter(tag_id__in=ids).order_by('-updated_at','-pk').first()
        associated=paper.tags.filter(pk__in=ids).exists()
        would_add=(decision is not None and not decision.removed) or (decision is None and associated)
        if would_add and not paper.tags.filter(pk=target_id).exists() and paper.tags.exclude(pk__in=sources).count()>=5:
            raise ValueError('合并将使某篇论文超过5个标签，请先明确调整该文章的标签。')
        if decision:
            row,_=PaperTagDecision.objects.get_or_create(paper=paper,tag=target,
                defaults={'user_id':decision.user_id,'removed':decision.removed})
            PaperTagDecision.objects.filter(pk=row.pk).update(user_id=decision.user_id,removed=decision.removed,updated_at=decision.updated_at)
            if decision.removed:paper.tags.remove(target)
            else:paper.tags.add(target)
        elif associated:paper.tags.add(target)
        paper.tags.remove(*sources)
    CandidateTagBinding.objects.filter(tag_id__in=sources).update(tag=target)
    Tag.objects.filter(pk__in=sources).update(active=False)
    return target
