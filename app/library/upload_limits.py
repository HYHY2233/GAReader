from django.core.files.uploadhandler import FileUploadHandler, StopUpload

class LimitedUploadHandler(FileUploadHandler):
    def __init__(self, request=None):
        super().__init__(request)
        self.total = 0
        self.batch=None;self.last_percent=-1;self.count=0
        if request and request.path.startswith('/batches/') and request.path.endswith('/upload/'):
            try:
                from .models import BatchJob
                import uuid
                key=uuid.UUID(request.path.split('/')[2])
                if request.user.is_authenticated:self.batch=BatchJob.objects.filter(pk=key,owner=request.user,state__in=['uploading','receiving']).first()
            except (ValueError,AttributeError):pass
    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.size = 0
        self.limit = {'html': 50, 'pdf': 100, 'mapping': 5, 'source': 150, 'result': 200}.get(self.field_name, 0) * 1024**2
        self.count+=1
        if self.batch and self.field_name=='files':self.limit=(150 if self.batch.kind=='task' else 400)*1024**2
        if self.batch and self.count>5:self.limit=0
    def receive_data_chunk(self, raw_data, start):
        self.size += len(raw_data)
        self.total += len(raw_data)
        if self.size > self.limit or self.total > (400 if self.batch else 200) * 1024**2:
            self.request.upload_limit_error = True
            raise StopUpload(connection_reset=False)
        if self.batch:
            from .models import BatchJob
            from django.utils import timezone
            expected=sum(s['size'] for s in self.batch.specs);percent=min(99,int(self.total*100/expected))
            if percent!=self.last_percent:
                self.last_percent=percent
                if BatchJob.objects.filter(pk=self.batch.pk,cancel_requested=True).exists():raise StopUpload(connection_reset=False)
                BatchJob.objects.filter(pk=self.batch.pk,state__in=['uploading','receiving']).update(received_bytes=min(self.total,expected),updated_at=timezone.now())
        return raw_data
    def file_complete(self, file_size): return None
