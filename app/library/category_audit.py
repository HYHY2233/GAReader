"""Real M2M changes in the same transaction, including upload/admin paths."""
from contextlib import contextmanager
from contextvars import ContextVar
from django.db.models import F
from django.db.models.signals import m2m_changed
from django.dispatch import receiver
from .models import Paper, CategoryEvent
_actor = ContextVar('category_actor', default=None)

@contextmanager
def category_actor(user):
    token = _actor.set(user if user and user.is_authenticated else None)
    try: yield
    finally: _actor.reset(token)

class CategoryActorMiddleware:
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        with category_actor(request.user): return self.get_response(request)

@receiver(m2m_changed, sender=Paper.categories.through)
def record_membership(sender, instance, action, reverse, pk_set, using, **kwargs):
    links = sender.objects.using(using)
    if action in ('pre_remove', 'pre_clear'):
        rows = links.filter(category_id=instance.pk) if reverse else links.filter(paper_id=instance.pk)
        if action == 'pre_remove': rows = rows.filter(**({'paper_id__in':pk_set} if reverse else {'category_id__in':pk_set}))
        instance._category_removed = list(rows.values_list('paper_id','category_id'))
        return
    if action == 'post_add':
        pairs = [(p, instance.pk) for p in pk_set] if reverse else [(instance.pk,c) for c in pk_set]
        verb = 'added'
    elif action in ('post_remove','post_clear'):
        pairs = getattr(instance,'_category_removed',[]); instance._category_removed = []
        verb = 'removed'
    else: return
    actor = _actor.get()
    label = f'{actor.first_name or actor.username}（{actor.username} · #{actor.pk}）' if actor else '未知（系统操作）'
    papers = Paper.objects.using(using).in_bulk({p for p,c in pairs})
    CategoryEvent.objects.using(using).bulk_create([
        CategoryEvent(category_id=c,paper_id=p,paper_id_snapshot=p,paper_title=papers[p].title_zh,
                      actor=actor,actor_label=label,action=verb) for p,c in pairs])
    if pairs: Paper.objects.using(using).filter(pk__in=papers).update(category_version=F('category_version')+1)
