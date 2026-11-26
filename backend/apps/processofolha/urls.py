from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("folha/processos", views.PayrollProcessViewSet, basename="payroll-process")

urlpatterns = router.urls
