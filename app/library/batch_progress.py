"""Real completed-check/file counters. No elapsed-time progress estimates."""
from django.utils import timezone
from .models import BatchItem, BatchJob
from .result_packages import PackageError

class BatchCancelled(PackageError):
    def __init__(self):super().__init__('CANCELLED','已取消；当前隔离解析结束后停止，不会自动发布。')

class Reporter:
    def __init__(self,item,total):
        self.item=item;self.total=total;self.completed=0;self.last=None
    def check(self):
        if BatchJob.objects.filter(pk=self.item.job_id,cancel_requested=True).exists():raise BatchCancelled()
    def bind(self,preparation):
        BatchItem.objects.filter(pk=self.item.pk).update(preparation=preparation)
    def write(self,stage,done=0,total=None):
        fraction=min(done/total,1) if total else 0
        percent=min(99,int(100*(self.completed+fraction)/self.total))
        key=(stage,percent,done if total and total<100 else None,total)
        if key==self.last:return
        self.check();self.last=key
        BatchItem.objects.filter(pk=self.item.pk).update(stage=stage,stage_done=done,stage_total=total,
            percent=percent,checks_done=self.completed,checks_total=self.total,updated_at=timezone.now())
    def stage(self,label,total=None):self.write(label,0,total)
    def tick(self,label,done,total):self.write(label,done,total)
    def done(self,label):
        self.check();self.completed+=1;self.last=None;self.write(label)

def stage(progress,label,total=None):
    if progress:progress.stage(label,total)
def tick(progress,label,done,total):
    if progress:progress.tick(label,done,total)
def done(progress,label):
    if progress:progress.done(label)
