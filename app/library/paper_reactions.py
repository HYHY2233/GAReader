from django.db.models import Count, Q

from .models import PaperReaction


def paper_reaction_states(papers, user):
    states = {str(paper.pk): {'counts': {}, 'mine': None} for paper in papers}
    if not states:
        return states
    rows = (PaperReaction.objects.filter(paper_id__in=states)
            .values('paper_id', 'emoji')
            .annotate(total=Count('pk'), own=Count('pk', filter=Q(user=user))))
    for row in rows:
        state = states[str(row['paper_id'])]
        state['counts'][row['emoji']] = row['total']
        if row['own']:
            state['mine'] = row['emoji']
    return states
