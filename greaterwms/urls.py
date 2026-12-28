from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve as static_serve
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny

from . import views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', views.health, name='api-health'),
    path('api/', include('accounts.urls')),
    path('api/', include('labs.urls')),
    path('api/', include('inventory.urls')),
    path('api/', include('usage.urls')),
    path('api/', include('compliance.urls')),
    path('api/', include('reports.urls')),
    path('api/', include('equipment.urls')),
    path(
        'api/schema/',
        SpectacularAPIView.as_view(permission_classes=[AllowAny]),
        name='schema',
    ),
    path(
        'api/docs/',
        SpectacularRedocView.as_view(url_name='schema', permission_classes=[AllowAny]),
        name='docs',
    ),
    path(
        'api/debug/',
        SpectacularSwaggerView.as_view(url_name='schema', permission_classes=[AllowAny]),
        name='swagger-ui',
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

spa_dist = settings.BASE_DIR / 'app' / 'dist' / 'spa'
urlpatterns += [
    re_path(r'^assets/(?P<path>.*)$', static_serve, {'document_root': spa_dist / 'assets'}),
    re_path(
        r'^(?P<path>(?:manifest\.webmanifest|sw\.js|registerSW\.js|workbox-[^/]+\.js))$',
        static_serve,
        {'document_root': spa_dist},
    ),
    re_path(r'^(?!api/|admin/|static/|media/).*$', views.spa_index, name='spa-index'),
]
