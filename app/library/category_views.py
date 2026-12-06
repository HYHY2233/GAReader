from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_http_methods
from .models import Category, CategoryEvent, Paper
from .category_policy import registered_reader,create_category,change_membership,update_category,CategoryConflict
from .forms import CategoryEditForm
from .views import api,payload,visible_paper

def visible_papers(user):
    return Paper.objects.all() if user.is_staff else Paper.objects.filter(visible=True)

def category_rows(user):
    return Category.objects.select_related('creator').annotate(paper_count=Count('paper',filter=Q() if user.is_staff else Q(paper__visible=True),distinct=True))

@login_required
@require_http_methods(['GET','POST'])
def index(request):
    error=''
    if request.method=='POST':
        if not registered_reader(request.user):return render(request,'library/category_index.html',{'categories':category_rows(request.user),'error':'仅注册账号可创建分类。'},status=403)
        try:
            category,created=create_category(request.POST.get('name'),request.user,request.POST.get('description',''))
            return redirect('category-detail',pk=category.pk)
        except ValueError as e:error=str(e)
    return render(request,'library/category_index.html',{'categories':category_rows(request.user),'can_manage':registered_reader(request.user),'error':error})

@login_required
@require_http_methods(['GET','POST'])
def detail(request,pk):
    category=get_object_or_404(Category.objects.select_related('creator'),pk=pk)
    editing=request.method=='POST' and request.POST.get('action')=='edit'
    form=CategoryEditForm(request.POST if editing else None,initial={'name':category.name,'description':category.description,'version':category.version})
    status=200
    if request.method=='POST':
        if not registered_reader(request.user):return JsonResponse({'error':'仅注册账号可调整分类。'},status=403)
        if editing:
            status=400
            if form.is_valid():
                try:
                    update_category(category,form.cleaned_data['name'],form.cleaned_data['description'],request.user,form.cleaned_data['version'])
                    return redirect('category-detail',pk=category.pk)
                except CategoryConflict as e:form.add_error(None,str(e));status=409
                except ValueError as e:form.add_error(None,str(e))
        else:
            if request.POST.get('action') not in ('add','remove'):return JsonResponse({'error':'操作无效。'},status=400)
            try:paper=visible_paper(request,request.POST.get('paper'))
            except (ValueError,TypeError,ValidationError):return JsonResponse({'error':'论文编号无效。'},status=400)
            change_membership(category,paper,request.user,request.POST['action']=='add')
            return redirect('category-detail',pk=category.pk)
    query=request.GET.get('q','').strip()[:200]
    papers=visible_papers(request.user).select_related('submitter')
    members=papers.filter(categories=category).order_by('-created_at','id')
    matches=papers.exclude(categories=category).filter(Q(title_zh__icontains=query)|Q(title_en__icontains=query)).order_by('-created_at','id') if query else papers.none()
    events=category.events.select_related('paper')
    if not request.user.is_staff:events=events.filter(Q(action='updated')|Q(paper__visible=True))
    return render(request,'library/category_detail.html',{'category':category,'members':Paginator(members,20).get_page(request.GET.get('page')),
        'events':Paginator(events,30).get_page(request.GET.get('history')),'matches':matches[:30],'query':query,
        'can_manage':registered_reader(request.user),'edit_form':form,'editing':editing},status=status)

@api
@require_http_methods(['PUT','DELETE'])
def membership(request,pk,paper_id):
    if not registered_reader(request.user):return JsonResponse({'error':'仅注册账号可调整分类。'},status=403)
    payload(request,[])
    category=get_object_or_404(Category,pk=pk);paper=visible_paper(request,paper_id)
    change_membership(category,paper,request.user,request.method=='PUT')
    paper.refresh_from_db(fields=['category_version'])
    return JsonResponse({'present':request.method=='PUT','version':paper.category_version})
