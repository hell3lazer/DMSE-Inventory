from django.conf import settings
from django.http import HttpResponse, JsonResponse


def health(request):
    return JsonResponse({
        'status': 'ok',
        'service': 'DMSE Inventory',
        'version': '0.1.0',
    })


def spa_index(request, *_args, **_kwargs):
    index_path = settings.BASE_DIR / 'app' / 'dist' / 'spa' / 'index.html'
    if index_path.exists():
        return HttpResponse(index_path.read_bytes(), content_type='text/html')
    return HttpResponse(
        'DMSE Inventory API is running. Build the PWA in app/ with "npm run build" to serve the UI.',
        content_type='text/plain',
    )
