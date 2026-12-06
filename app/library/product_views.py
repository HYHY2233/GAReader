"""Small authenticated reader actions; all labels are rendered as text."""
from django.db import transaction
from django.db.models import Count, F
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_GET
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from .models import Comment, CommentReaction, Paper, PaperTagDecision, Tag
from .paper_reactions import paper_reaction_states
from .reaction_catalog import REACTION_IDS
from .views import api, payload, visible_paper
from .vocabulary import catalog, resolve_tag, lookup_tag, clean_tag
from .category_policy import registered_reader, can_change_categories, assign_categories, create_category, CategoryConflict
from .models import Category

@login_required
@require_GET
def interaction_lab(request):
    return render(request, 'library/interaction_lab.html')

@api
@require_http_methods(['GET', 'POST'])
def categories(request):
    if request.method == 'POST':
        if not registered_reader(request.user): return JsonResponse({'error':'只有正式账号可以创建分类。'}, status=403)
        data = payload(request, ['name','description'])
        try: item, created = create_category(data.get('name'), request.user,data.get('description',''))
        except ValueError as error: return JsonResponse({'error':str(error)}, status=400)
        return JsonResponse({'id':item.pk, 'name':item.name}, status=201 if created else 200)
    return JsonResponse({'categories':list(Category.objects.values('id','name')), 'can_create':registered_reader(request.user)})

@api
@require_http_methods(['GET', 'PUT'])
def paper_categories(request, pk):
    paper = visible_paper(request, pk)
    if request.method == 'PUT':
        if not can_change_categories(request.user, paper):
            return JsonResponse({'error':'仅注册账号可修改论文分类。'}, status=403)
        data = payload(request, ['categories','version'])
        if not isinstance(data.get('categories'), list): raise ValueError()
        if type(data.get('version')) is not int:return JsonResponse({'error':'请刷新分类后重试。'},status=409)
        try: assign_categories(paper, data['categories'], request.user,data['version'])
        except CategoryConflict as error:return JsonResponse({'error':str(error)},status=409)
        except ValueError as error: return JsonResponse({'error':str(error)}, status=400)
    paper.refresh_from_db(fields=['category_version'])
    return JsonResponse({'version':paper.category_version,'categories':list(paper.categories.values('id','name')),
        'choices':list(Category.objects.values('id','name')), 'can_edit':can_change_categories(request.user,paper),
        'historical_over_limit':False})

def reaction_data(comment, user):
    if comment.hidden or comment.deleted or (comment.parent_id and comment.parent.hidden):
        return {'counts': {}, 'mine': None, 'version':comment.reaction_version}
    rows = comment.reactions
    return {'counts': {r['emoji']: r['n'] for r in rows.values('emoji').annotate(n=Count('id'))},
            'mine': rows.filter(user=user).values_list('emoji', flat=True).first(), 'version':comment.reaction_version}


def requested_reaction(request):
    data = payload(request, ['emoji'] if request.method == 'PUT' else [])
    if request.method == 'DELETE':
        return None
    emoji = data.get('emoji')
    if not isinstance(emoji, str) or emoji not in REACTION_IDS:
        raise ValueError()
    return emoji


@api
@require_http_methods(['PUT', 'DELETE'])
def paper_reaction(request, pk):
    emoji = requested_reaction(request)
    with transaction.atomic():
        paper = get_object_or_404(Paper.objects.select_for_update(), pk=pk, visible=True)
        if emoji is None:
            paper.reactions.filter(user=request.user).delete()
        else:
            paper.reactions.update_or_create(user=request.user, defaults={'emoji': emoji})
        state = paper_reaction_states([paper], request.user)[str(pk)]
    return JsonResponse(state)


@api
@require_http_methods(['PUT', 'DELETE'])
def reaction(request, pk, comment_id):
    paper = visible_paper(request, pk)
    emoji = requested_reaction(request)
    with transaction.atomic():
        c = get_object_or_404(Comment.objects.select_for_update(), pk=comment_id, paper=paper,
                              hidden=False, deleted=False)
        if c.parent_id and c.parent.hidden:
            return JsonResponse({'error': '这条讨论已隐藏。'}, status=403)
        previous=CommentReaction.objects.filter(comment=c,user=request.user).values_list('emoji',flat=True).first()
        changed=previous is not None if request.method=='DELETE' else previous != emoji
        if request.method == 'DELETE':
            CommentReaction.objects.filter(comment=c, user=request.user).delete()
        else:
            CommentReaction.objects.update_or_create(comment=c, user=request.user, defaults={'emoji': emoji})
        # Wake the existing differential annotation refresh without changing edit versions.
        if changed:Comment.objects.filter(pk=c.pk).update(updated_at=timezone.now(),reaction_version=F('reaction_version')+1)
        c.refresh_from_db(fields=['reaction_version'])
        result = reaction_data(c, request.user)
    return JsonResponse(result)

@api
@require_GET
def comment_reactions(request,pk):
    paper=visible_paper(request,pk)
    raw=request.GET.get('ids','')
    if not raw or len(raw)>4000:raise ValueError()
    parts=raw.split(',')
    if len(parts)>200 or any(not p.isascii() or not p.isdecimal() or len(p)>19 for p in parts):raise ValueError()
    ids={int(p) for p in parts}
    if any(p>9223372036854775807 for p in ids):raise ValueError()
    with transaction.atomic():
        comments=list(Comment.objects.filter(pk__in=ids,paper=paper,hidden=False,deleted=False,annotation__isnull=True)
            .exclude(parent__hidden=True).exclude(parent__annotation__isnull=False))
        visible={c.pk:c for c in comments};counts={};mine={}
        for row in CommentReaction.objects.filter(comment_id__in=visible).values('comment_id','emoji').annotate(n=Count('id')):
            counts.setdefault(row['comment_id'],{})[row['emoji']]=row['n']
        mine=dict(CommentReaction.objects.filter(comment_id__in=visible,user=request.user).values_list('comment_id','emoji'))
        states=[{'id':i,'available':i in visible,'reaction':{'counts':counts.get(i,{}),'mine':mine.get(i),
            'version':visible[i].reaction_version if i in visible else None}} for i in sorted(ids)]
    return JsonResponse({'states':states})

def tag_data(paper):
    return [{'id': t.pk, 'name': t.name, 'active': t.active} for t in paper.tags.all()]

@api
@require_http_methods(['GET', 'POST'])
def paper_tags(request, pk):
    paper = visible_paper(request, pk)
    if request.method == 'POST':
        data = payload(request, ['action', 'name', 'tag_id'])
        with transaction.atomic():
            paper = Paper.objects.select_for_update().get(pk=paper.pk)
            if data.get('action') == 'add':
                name = clean_tag(data.get('name'))
                existing = lookup_tag(name)
                if paper.tags.count() >= 5 and (existing is None or not paper.tags.filter(pk=existing.pk).exists()):
                    return JsonResponse({'error': '每篇最多 5 个标签，请先移除不适用的标签。'}, status=400)
                if existing is not None and not existing.active:
                    return JsonResponse({'error': '此标签已停用，请选择其它标签。'}, status=400)
                tag = resolve_tag(name)
                paper.tags.add(tag)
                removed = False
            elif data.get('action') == 'remove' and type(data.get('tag_id')) is int:
                tag = get_object_or_404(Tag, pk=data['tag_id'], paper=paper)
                paper.tags.remove(tag)
                removed = True
            else:
                raise ValueError()
            PaperTagDecision.objects.update_or_create(paper=paper, tag=tag,
                defaults={'user': request.user, 'removed': removed})
    return JsonResponse({'tags': tag_data(paper), 'candidates': catalog()['tags']})
